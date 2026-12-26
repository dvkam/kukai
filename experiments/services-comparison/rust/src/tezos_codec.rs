//! Pure Rust Tezos U025 (PsUshuai) unsigned manager operation encoder & strict decoder.
//!
//! Zero-`unsafe`, `wasm32-unknown-unknown`-compatible, designed for differential verification
//! against pinned Octez `025-PsUshuai.operation.unsigned` and Taquito 25.1.1 (P3-07 / Q-09).

use blake2::{
  digest::{consts::U32, Digest},
  Blake2b,
};
use sha2::Sha256;

/// Tezos generic operation watermark (`0x03`), prepended before Blake2b-256 hashing.
pub const GENERIC_WATERMARK: u8 = 0x03;

const BRANCH_PREFIX: [u8; 2] = [1, 52]; // B...
const TZ1_PREFIX: [u8; 3] = [6, 161, 159];
const TZ2_PREFIX: [u8; 3] = [6, 161, 161];
const TZ3_PREFIX: [u8; 3] = [6, 161, 164];
const TZ4_PREFIX: [u8; 3] = [6, 161, 166];
const TZ5_PREFIX: [u8; 3] = [6, 161, 169];
const KT1_PREFIX: [u8; 3] = [2, 90, 121];

const EDPK_PREFIX: [u8; 4] = [13, 15, 37, 217];
const SPPK_PREFIX: [u8; 4] = [3, 254, 226, 86];
const P2PK_PREFIX: [u8; 4] = [3, 178, 139, 127];
const BLPK_PREFIX: [u8; 4] = [6, 149, 135, 204];
const BLSIG_PREFIX: [u8; 4] = [40, 171, 64, 207];

/// Octez wraps every manager-operation natural in `check_size 10` (operation_repr.ml, tez_repr.ml).
const MAX_ZARITH_BYTES: u32 = 10;
/// Octez stores mutez as int64.
const MAX_MUTEZ: u128 = i64::MAX as u128;
/// Octez stores gas in thousandths in a saturating 62-bit integer (gas_limit_repr.ml).
const MAX_GAS: u128 = ((1 << 62) - 2) / 1000;

const OP_TAG_REVEAL: u8 = 107;
const OP_TAG_TRANSACTION: u8 = 108;

/// Explicit default Unit parameters bytes: `0xff 0x00 0x00000002 0x03 0x0b`.
/// Octez drops this on decode while Taquito retains it; both normalize to `0x00` on encode.
const EXPLICIT_DEFAULT_UNIT_PARAMS: [u8; 8] = [0xff, 0x00, 0x00, 0x00, 0x00, 0x02, 0x03, 0x0b];

pub type Blake2b256 = Blake2b<U32>;

#[derive(Debug, PartialEq, Eq, Clone)]
pub enum CodecError {
  InvalidBase58,
  InvalidChecksum,
  InvalidPrefix,
  InvalidLength,
  Truncated,
  TrailingBytes,
  NonCanonicalZarith,
  ZarithOverflow,
  UnknownImplicitTag(u8),
  UnknownContractTag(u8),
  NonZeroKt1Padding,
  UnknownPublicKeyTag(u8),
  UnknownOperationTag(u8),
  InvalidParametersFlag(u8),
  NonCanonicalDefaultUnitParameters,
  UnsupportedParameters,
  InvalidProofFlag(u8),
  InvalidProofLength(usize),
}

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum ImplicitKind {
  Tz1,
  Tz2,
  Tz3,
  Tz4,
  Tz5,
}

impl ImplicitKind {
  fn tag(self) -> u8 {
    match self {
      Self::Tz1 => 0x00,
      Self::Tz2 => 0x01,
      Self::Tz3 => 0x02,
      Self::Tz4 => 0x03,
      Self::Tz5 => 0x04,
    }
  }

  fn from_tag(tag: u8) -> Result<Self, CodecError> {
    match tag {
      0x00 => Ok(Self::Tz1),
      0x01 => Ok(Self::Tz2),
      0x02 => Ok(Self::Tz3),
      0x03 => Ok(Self::Tz4),
      0x04 => Ok(Self::Tz5),
      other => Err(CodecError::UnknownImplicitTag(other)),
    }
  }

  fn prefix(self) -> [u8; 3] {
    match self {
      Self::Tz1 => TZ1_PREFIX,
      Self::Tz2 => TZ2_PREFIX,
      Self::Tz3 => TZ3_PREFIX,
      Self::Tz4 => TZ4_PREFIX,
      Self::Tz5 => TZ5_PREFIX,
    }
  }
}

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub struct ImplicitAddress {
  pub kind: ImplicitKind,
  pub hash: [u8; 20],
}

impl ImplicitAddress {
  pub fn from_b58check(address: &str) -> Result<Self, CodecError> {
    let raw = b58check_decode(address)?;
    if raw.len() != 23 {
      return Err(CodecError::InvalidLength);
    }
    let kind = match [raw[0], raw[1], raw[2]] {
      TZ1_PREFIX => ImplicitKind::Tz1,
      TZ2_PREFIX => ImplicitKind::Tz2,
      TZ3_PREFIX => ImplicitKind::Tz3,
      TZ4_PREFIX => ImplicitKind::Tz4,
      TZ5_PREFIX => ImplicitKind::Tz5,
      _ => return Err(CodecError::InvalidPrefix),
    };
    let mut hash = [0u8; 20];
    hash.copy_from_slice(&raw[3..]);
    Ok(Self { kind, hash })
  }

  pub fn to_b58check(&self) -> String {
    b58check_encode(&self.kind.prefix(), &self.hash)
  }
}

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum ContractAddress {
  Implicit(ImplicitAddress),
  Originated([u8; 20]),
}

impl ContractAddress {
  pub fn from_b58check(address: &str) -> Result<Self, CodecError> {
    if address.starts_with("KT1") {
      let raw = b58check_decode(address)?;
      if raw.len() != 23 {
        return Err(CodecError::InvalidLength);
      }
      if raw[..3] != KT1_PREFIX {
        return Err(CodecError::InvalidPrefix);
      }
      let mut hash = [0u8; 20];
      hash.copy_from_slice(&raw[3..]);
      Ok(Self::Originated(hash))
    } else {
      Ok(Self::Implicit(ImplicitAddress::from_b58check(address)?))
    }
  }

  pub fn to_b58check(&self) -> String {
    match self {
      Self::Implicit(addr) => addr.to_b58check(),
      Self::Originated(hash) => b58check_encode(&KT1_PREFIX, hash),
    }
  }
}

#[derive(Debug, PartialEq, Eq, Clone)]
pub enum PublicKey {
  Ed25519([u8; 32]),
  Secp256k1([u8; 33]),
  P256([u8; 33]),
  Bls([u8; 48]),
}

impl PublicKey {
  pub fn from_b58check(pk: &str) -> Result<Self, CodecError> {
    let raw = b58check_decode(pk)?;
    if raw.len() < 4 {
      return Err(CodecError::InvalidLength);
    }
    let prefix = [raw[0], raw[1], raw[2], raw[3]];
    let body = &raw[4..];
    match prefix {
      EDPK_PREFIX => {
        let arr: [u8; 32] = body.try_into().map_err(|_| CodecError::InvalidLength)?;
        Ok(Self::Ed25519(arr))
      }
      SPPK_PREFIX => {
        let arr: [u8; 33] = body.try_into().map_err(|_| CodecError::InvalidLength)?;
        Ok(Self::Secp256k1(arr))
      }
      P2PK_PREFIX => {
        let arr: [u8; 33] = body.try_into().map_err(|_| CodecError::InvalidLength)?;
        Ok(Self::P256(arr))
      }
      BLPK_PREFIX => {
        let arr: [u8; 48] = body.try_into().map_err(|_| CodecError::InvalidLength)?;
        Ok(Self::Bls(arr))
      }
      _ => Err(CodecError::InvalidPrefix),
    }
  }

  pub fn to_b58check(&self) -> String {
    match self {
      Self::Ed25519(b) => b58check_encode(&EDPK_PREFIX, b),
      Self::Secp256k1(b) => b58check_encode(&SPPK_PREFIX, b),
      Self::P256(b) => b58check_encode(&P2PK_PREFIX, b),
      Self::Bls(b) => b58check_encode(&BLPK_PREFIX, b),
    }
  }

  fn encode_into(&self, out: &mut Vec<u8>) {
    match self {
      Self::Ed25519(b) => {
        out.push(0x00);
        out.extend_from_slice(b);
      }
      Self::Secp256k1(b) => {
        out.push(0x01);
        out.extend_from_slice(b);
      }
      Self::P256(b) => {
        out.push(0x02);
        out.extend_from_slice(b);
      }
      Self::Bls(b) => {
        out.push(0x03);
        out.extend_from_slice(b);
      }
    }
  }
}

#[derive(Debug, PartialEq, Eq, Clone)]
pub struct TransactionOp {
  pub branch: [u8; 32],
  pub source: ImplicitAddress,
  pub fee: u128,
  pub counter: u128,
  pub gas_limit: u128,
  pub storage_limit: u128,
  pub amount: u128,
  pub destination: ContractAddress,
}

#[derive(Debug, PartialEq, Eq, Clone)]
pub struct RevealOp {
  pub branch: [u8; 32],
  pub source: ImplicitAddress,
  pub fee: u128,
  pub counter: u128,
  pub gas_limit: u128,
  pub storage_limit: u128,
  pub public_key: PublicKey,
  pub proof: Option<[u8; 96]>,
}

#[derive(Debug, PartialEq, Eq, Clone)]
pub enum UnsignedManagerOp {
  Transaction(TransactionOp),
  Reveal(RevealOp),
}

pub fn decode_branch_b58check(branch: &str) -> Result<[u8; 32], CodecError> {
  let raw = b58check_decode(branch)?;
  if raw.len() != 34 {
    return Err(CodecError::InvalidLength);
  }
  if raw[..2] != BRANCH_PREFIX {
    return Err(CodecError::InvalidPrefix);
  }
  let mut out = [0u8; 32];
  out.copy_from_slice(&raw[2..]);
  Ok(out)
}

pub fn encode_branch_b58check(branch: &[u8; 32]) -> String {
  b58check_encode(&BRANCH_PREFIX, branch)
}

pub fn decode_blsig_b58check(proof: &str) -> Result<[u8; 96], CodecError> {
  let raw = b58check_decode(proof)?;
  if raw.len() != 100 {
    return Err(CodecError::InvalidLength);
  }
  if raw[..4] != BLSIG_PREFIX {
    return Err(CodecError::InvalidPrefix);
  }
  let mut out = [0u8; 96];
  out.copy_from_slice(&raw[4..]);
  Ok(out)
}

pub fn encode_blsig_b58check(proof: &[u8; 96]) -> String {
  b58check_encode(&BLSIG_PREFIX, proof)
}

pub fn b58check_encode(prefix: &[u8], payload: &[u8]) -> String {
  let mut raw = Vec::with_capacity(prefix.len() + payload.len() + 4);
  raw.extend_from_slice(prefix);
  raw.extend_from_slice(payload);
  let checksum = double_sha256_checksum(&raw);
  raw.extend_from_slice(&checksum);
  bs58::encode(raw).into_string()
}

pub fn b58check_decode(encoded: &str) -> Result<Vec<u8>, CodecError> {
  let raw = bs58::decode(encoded)
    .into_vec()
    .map_err(|_| CodecError::InvalidBase58)?;
  if raw.len() < 4 {
    return Err(CodecError::InvalidLength);
  }
  let split = raw.len() - 4;
  let (body, checksum) = raw.split_at(split);
  if double_sha256_checksum(body) != checksum {
    return Err(CodecError::InvalidChecksum);
  }
  Ok(body.to_vec())
}

fn double_sha256_checksum(data: &[u8]) -> [u8; 4] {
  let first = Sha256::digest(data);
  let second = Sha256::digest(first);
  [second[0], second[1], second[2], second[3]]
}

pub fn encode_zarith_nat(mut value: u128, out: &mut Vec<u8>) {
  loop {
    let mut byte = (value & 0x7f) as u8;
    value >>= 7;
    if value != 0 {
      byte |= 0x80;
    }
    out.push(byte);
    if value == 0 {
      break;
    }
  }
}

pub fn decode_zarith_nat(data: &[u8], pos: &mut usize) -> Result<u128, CodecError> {
  let mut value: u128 = 0;
  let mut shift: u32 = 0;
  loop {
    if *pos >= data.len() {
      return Err(CodecError::Truncated);
    }
    let byte = data[*pos];
    *pos += 1;
    if shift > 0 && byte == 0 {
      return Err(CodecError::NonCanonicalZarith);
    }
    if shift >= 7 * MAX_ZARITH_BYTES {
      return Err(CodecError::ZarithOverflow);
    }
    value |= u128::from(byte & 0x7f) << shift;
    if (byte & 0x80) == 0 {
      return Ok(value);
    }
    shift += 7;
  }
}

pub fn encode_unsigned_op(op: &UnsignedManagerOp) -> Vec<u8> {
  let mut out = Vec::with_capacity(128);
  match op {
    UnsignedManagerOp::Transaction(tx) => {
      out.extend_from_slice(&tx.branch);
      out.push(OP_TAG_TRANSACTION);
      out.push(tx.source.kind.tag());
      out.extend_from_slice(&tx.source.hash);
      encode_zarith_nat(tx.fee, &mut out);
      encode_zarith_nat(tx.counter, &mut out);
      encode_zarith_nat(tx.gas_limit, &mut out);
      encode_zarith_nat(tx.storage_limit, &mut out);
      encode_zarith_nat(tx.amount, &mut out);
      match tx.destination {
        ContractAddress::Implicit(addr) => {
          out.push(0x00);
          out.push(addr.kind.tag());
          out.extend_from_slice(&addr.hash);
        }
        ContractAddress::Originated(hash) => {
          out.push(0x01);
          out.extend_from_slice(&hash);
          out.push(0x00);
        }
      }
      out.push(0x00); // absent parameters (canonical)
    }
    UnsignedManagerOp::Reveal(rev) => {
      out.extend_from_slice(&rev.branch);
      out.push(OP_TAG_REVEAL);
      out.push(rev.source.kind.tag());
      out.extend_from_slice(&rev.source.hash);
      encode_zarith_nat(rev.fee, &mut out);
      encode_zarith_nat(rev.counter, &mut out);
      encode_zarith_nat(rev.gas_limit, &mut out);
      encode_zarith_nat(rev.storage_limit, &mut out);
      rev.public_key.encode_into(&mut out);
      match rev.proof {
        None => out.push(0x00),
        Some(proof) => {
          out.push(0xff);
          out.extend_from_slice(&(proof.len() as u32).to_be_bytes());
          out.extend_from_slice(&proof);
        }
      }
    }
  }
  out
}

/// Strictly decode an unsigned U025 manager operation.
///
/// Rejects truncated input, trailing bytes, non-canonical Zarith integers, unknown tags,
/// and non-canonical explicit default `Unit` parameters (`NonCanonicalDefaultUnitParameters`),
/// enforcing the approval-binding requirement that signers bind exact canonical bytes.
pub fn decode_unsigned_op_strict(bytes: &[u8]) -> Result<UnsignedManagerOp, CodecError> {
  if bytes.len() < 33 {
    return Err(CodecError::Truncated);
  }
  let mut branch = [0u8; 32];
  branch.copy_from_slice(&bytes[..32]);
  let mut pos = 32;
  let op_tag = read_u8(bytes, &mut pos)?;

  let op = match op_tag {
    OP_TAG_TRANSACTION => {
      let source = read_implicit(bytes, &mut pos)?;
      let fee = read_bounded_nat(bytes, &mut pos, MAX_MUTEZ)?;
      let counter = decode_zarith_nat(bytes, &mut pos)?;
      let gas_limit = read_bounded_nat(bytes, &mut pos, MAX_GAS)?;
      let storage_limit = decode_zarith_nat(bytes, &mut pos)?;
      let amount = read_bounded_nat(bytes, &mut pos, MAX_MUTEZ)?;
      let destination = read_contract(bytes, &mut pos)?;
      let params_flag = read_u8(bytes, &mut pos)?;
      match params_flag {
        0x00 => {}
        0xff => {
          let remaining = &bytes[pos - 1..];
          if remaining == EXPLICIT_DEFAULT_UNIT_PARAMS {
            return Err(CodecError::NonCanonicalDefaultUnitParameters);
          }
          return Err(CodecError::UnsupportedParameters);
        }
        other => return Err(CodecError::InvalidParametersFlag(other)),
      }
      UnsignedManagerOp::Transaction(TransactionOp {
        branch,
        source,
        fee,
        counter,
        gas_limit,
        storage_limit,
        amount,
        destination,
      })
    }
    OP_TAG_REVEAL => {
      let source = read_implicit(bytes, &mut pos)?;
      let fee = read_bounded_nat(bytes, &mut pos, MAX_MUTEZ)?;
      let counter = decode_zarith_nat(bytes, &mut pos)?;
      let gas_limit = read_bounded_nat(bytes, &mut pos, MAX_GAS)?;
      let storage_limit = decode_zarith_nat(bytes, &mut pos)?;
      let public_key = read_public_key(bytes, &mut pos)?;
      let proof_flag = read_u8(bytes, &mut pos)?;
      let proof = match proof_flag {
        0x00 => None,
        0xff => {
          if pos + 4 > bytes.len() {
            return Err(CodecError::Truncated);
          }
          let len = u32::from_be_bytes([bytes[pos], bytes[pos + 1], bytes[pos + 2], bytes[pos + 3]])
            as usize;
          pos += 4;
          if len != 96 {
            return Err(CodecError::InvalidProofLength(len));
          }
          if pos + len > bytes.len() {
            return Err(CodecError::Truncated);
          }
          let mut arr = [0u8; 96];
          arr.copy_from_slice(&bytes[pos..pos + len]);
          pos += len;
          Some(arr)
        }
        other => return Err(CodecError::InvalidProofFlag(other)),
      };
      UnsignedManagerOp::Reveal(RevealOp {
        branch,
        source,
        fee,
        counter,
        gas_limit,
        storage_limit,
        public_key,
        proof,
      })
    }
    other => return Err(CodecError::UnknownOperationTag(other)),
  };

  if pos != bytes.len() {
    return Err(CodecError::TrailingBytes);
  }
  Ok(op)
}

/// Compute the Tezos generic-operation signing digest: `Blake2b-256(0x03 || unsigned_bytes)`.
pub fn tezos_generic_digest(unsigned: &[u8]) -> [u8; 32] {
  let mut hasher = Blake2b256::new();
  hasher.update([GENERIC_WATERMARK]);
  hasher.update(unsigned);
  let digest = hasher.finalize();
  let mut out = [0u8; 32];
  out.copy_from_slice(&digest);
  out
}

fn read_bounded_nat(bytes: &[u8], pos: &mut usize, max: u128) -> Result<u128, CodecError> {
  let value = decode_zarith_nat(bytes, pos)?;
  if value > max {
    return Err(CodecError::ZarithOverflow);
  }
  Ok(value)
}

fn read_u8(bytes: &[u8], pos: &mut usize) -> Result<u8, CodecError> {
  if *pos >= bytes.len() {
    return Err(CodecError::Truncated);
  }
  let b = bytes[*pos];
  *pos += 1;
  Ok(b)
}

fn read_fixed<const N: usize>(bytes: &[u8], pos: &mut usize) -> Result<[u8; N], CodecError> {
  if *pos + N > bytes.len() {
    return Err(CodecError::Truncated);
  }
  let mut arr = [0u8; N];
  arr.copy_from_slice(&bytes[*pos..*pos + N]);
  *pos += N;
  Ok(arr)
}

fn read_implicit(bytes: &[u8], pos: &mut usize) -> Result<ImplicitAddress, CodecError> {
  let tag = read_u8(bytes, pos)?;
  let kind = ImplicitKind::from_tag(tag)?;
  let hash = read_fixed::<20>(bytes, pos)?;
  Ok(ImplicitAddress { kind, hash })
}

fn read_contract(bytes: &[u8], pos: &mut usize) -> Result<ContractAddress, CodecError> {
  let tag = read_u8(bytes, pos)?;
  match tag {
    0x00 => Ok(ContractAddress::Implicit(read_implicit(bytes, pos)?)),
    0x01 => {
      let hash = read_fixed::<20>(bytes, pos)?;
      let padding = read_u8(bytes, pos)?;
      if padding != 0x00 {
        return Err(CodecError::NonZeroKt1Padding);
      }
      Ok(ContractAddress::Originated(hash))
    }
    other => Err(CodecError::UnknownContractTag(other)),
  }
}

fn read_public_key(bytes: &[u8], pos: &mut usize) -> Result<PublicKey, CodecError> {
  let tag = read_u8(bytes, pos)?;
  match tag {
    0x00 => Ok(PublicKey::Ed25519(read_fixed::<32>(bytes, pos)?)),
    0x01 => Ok(PublicKey::Secp256k1(read_fixed::<33>(bytes, pos)?)),
    0x02 => Ok(PublicKey::P256(read_fixed::<33>(bytes, pos)?)),
    0x03 => Ok(PublicKey::Bls(read_fixed::<48>(bytes, pos)?)),
    other => Err(CodecError::UnknownPublicKeyTag(other)),
  }
}
