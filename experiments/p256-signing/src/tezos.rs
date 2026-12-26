use blake2::{
  digest::{
    consts::{U20, U32},
    Digest,
  },
  Blake2b,
};
use cggmp24::{suite::Secp256r1, DataToSign};
use p256::{
  ecdsa::{signature::hazmat::PrehashVerifier, Signature, SigningKey, VerifyingKey},
  elliptic_curve::{ops::Reduce, scalar::IsHigh, ScalarPrimitive},
  NistP256, Scalar, U256,
};

pub const GENERIC_WATERMARK: u8 = 0x03;

// Tezos Base58Check prefixes for P-256 (tz3) keys and signatures.
pub const TZ3_PREFIX: [u8; 3] = [6, 161, 164];
pub const P2PK_PREFIX: [u8; 4] = [3, 178, 139, 127];
pub const P2SIG_PREFIX: [u8; 4] = [54, 240, 44, 52];
pub const P2SK_PREFIX: [u8; 4] = [16, 81, 238, 189];

// Synthetic U025 operation constants matching experiments/tezos-encoding/synthetic.json.
pub const SYNTHETIC_BRANCH: [u8; 32] = [0x42; 32];
pub const SYNTHETIC_TZ1_DESTINATION: [u8; 20] = [0xa5; 20];
pub const SYNTHETIC_FEE: u64 = 500;
pub const SYNTHETIC_REVEAL_COUNTER: u64 = 1;
pub const SYNTHETIC_TRANSFER_COUNTER: u64 = 2;
pub const SYNTHETIC_GAS_LIMIT: u64 = 1500;
pub const SYNTHETIC_STORAGE_LIMIT: u64 = 0;
pub const SYNTHETIC_TRANSFER_AMOUNT: u64 = 1_000_000;

pub const REVEAL_TAG: u8 = 0x6b;
pub const TRANSACTION_TAG: u8 = 0x6c;
pub const TZ3_KEY_TAG: u8 = 0x02;
pub const TZ1_KEY_TAG: u8 = 0x00;

fn encode_base58check(prefix: &[u8], payload: &[u8]) -> String {
  let mut buf = Vec::with_capacity(prefix.len() + payload.len());
  buf.extend_from_slice(prefix);
  buf.extend_from_slice(payload);
  bs58::encode(buf).with_check().into_string()
}

fn decode_base58check(
  encoded: &str,
  expected_prefix: &[u8],
  expected_len: usize,
) -> Result<Vec<u8>, String> {
  let raw = bs58::decode(encoded)
    .with_check(None)
    .into_vec()
    .map_err(|err| format!("invalid Base58Check encoding: {err}"))?;
  if raw.len() != expected_prefix.len() + expected_len {
    return Err(format!(
      "unexpected Base58Check payload length: got {}, expected {}",
      raw.len(),
      expected_prefix.len() + expected_len
    ));
  }
  if !raw.starts_with(expected_prefix) {
    return Err("unexpected Tezos Base58Check prefix".to_string());
  }
  Ok(raw[expected_prefix.len()..].to_vec())
}

pub fn p256_public_key_hash(compressed_pk: &[u8; 33]) -> [u8; 20] {
  let digest = Blake2b::<U20>::digest(compressed_pk);
  let mut pkh = [0u8; 20];
  pkh.copy_from_slice(&digest);
  pkh
}

pub fn encode_tz3(pkh: &[u8; 20]) -> String {
  encode_base58check(&TZ3_PREFIX, pkh)
}

pub fn decode_tz3(encoded: &str) -> Result<[u8; 20], String> {
  let bytes = decode_base58check(encoded, &TZ3_PREFIX, 20)?;
  bytes
    .try_into()
    .map_err(|_| "invalid tz3 payload length".to_string())
}

pub fn encode_p2pk(compressed_pk: &[u8; 33]) -> String {
  encode_base58check(&P2PK_PREFIX, compressed_pk)
}

pub fn decode_p2pk(encoded: &str) -> Result<[u8; 33], String> {
  let bytes = decode_base58check(encoded, &P2PK_PREFIX, 33)?;
  bytes
    .try_into()
    .map_err(|_| "invalid p2pk payload length".to_string())
}

pub fn encode_p2sig(raw_sig: &[u8; 64]) -> String {
  encode_base58check(&P2SIG_PREFIX, raw_sig)
}

pub fn decode_p2sig(encoded: &str) -> Result<[u8; 64], String> {
  let bytes = decode_base58check(encoded, &P2SIG_PREFIX, 64)?;
  bytes
    .try_into()
    .map_err(|_| "invalid p2sig payload length".to_string())
}

pub fn encode_p2sk(secret_scalar: &[u8; 32]) -> String {
  encode_base58check(&P2SK_PREFIX, secret_scalar)
}

pub fn decode_p2sk(encoded: &str) -> Result<[u8; 32], String> {
  let bytes = decode_base58check(encoded, &P2SK_PREFIX, 32)?;
  bytes
    .try_into()
    .map_err(|_| "invalid p2sk payload length".to_string())
}

fn push_zarith(out: &mut Vec<u8>, mut value: u64) {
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

/// Forge a U025 (`PsUshuai9`) unsigned `tz3` reveal operation (95 bytes, absent proof flag `0x00`).
pub fn forge_u025_tz3_reveal(
  branch: &[u8; 32],
  compressed_pk: &[u8; 33],
  fee: u64,
  counter: u64,
  gas_limit: u64,
  storage_limit: u64,
) -> Vec<u8> {
  let pkh = p256_public_key_hash(compressed_pk);
  let mut out = Vec::with_capacity(95);
  out.extend_from_slice(branch);
  out.push(REVEAL_TAG);
  out.push(TZ3_KEY_TAG);
  out.extend_from_slice(&pkh);
  push_zarith(&mut out, fee);
  push_zarith(&mut out, counter);
  push_zarith(&mut out, gas_limit);
  push_zarith(&mut out, storage_limit);
  out.push(TZ3_KEY_TAG);
  out.extend_from_slice(compressed_pk);
  out.push(0x00); // U025 optional proof field absent for tz3
  out
}

/// Forge a U025 (`PsUshuai9`) unsigned `tz3 -> tz1` transaction operation (86 bytes, absent parameters `0x00`).
#[allow(clippy::too_many_arguments)]
pub fn forge_u025_tz3_transfer(
  branch: &[u8; 32],
  source_pkh: &[u8; 20],
  destination_tz1_pkh: &[u8; 20],
  fee: u64,
  counter: u64,
  gas_limit: u64,
  storage_limit: u64,
  amount: u64,
) -> Vec<u8> {
  let mut out = Vec::with_capacity(86);
  out.extend_from_slice(branch);
  out.push(TRANSACTION_TAG);
  out.push(TZ3_KEY_TAG);
  out.extend_from_slice(source_pkh);
  push_zarith(&mut out, fee);
  push_zarith(&mut out, counter);
  push_zarith(&mut out, gas_limit);
  push_zarith(&mut out, storage_limit);
  push_zarith(&mut out, amount);
  out.push(0x00); // implicit contract destination tag
  out.push(TZ1_KEY_TAG);
  out.extend_from_slice(destination_tz1_pkh);
  out.push(0x00); // absent parameters flag
  out
}

pub fn watermarked_bytes(watermark: u8, unsigned_op: &[u8]) -> Vec<u8> {
  let mut out = Vec::with_capacity(1 + unsigned_op.len());
  out.push(watermark);
  out.extend_from_slice(unsigned_op);
  out
}

pub fn blake2b_256(bytes: &[u8]) -> [u8; 32] {
  let digest = Blake2b::<U32>::digest(bytes);
  let mut out = [0u8; 32];
  out.copy_from_slice(&digest);
  out
}

pub fn tezos_data_to_sign(unsigned_op: &[u8]) -> DataToSign<Secp256r1> {
  let watermarked = watermarked_bytes(GENERIC_WATERMARK, unsigned_op);
  DataToSign::from_different_digest(Blake2b::<U32>::new().chain_update(&watermarked))
}

pub fn is_canonical_low_s(raw_sig: &[u8; 64]) -> bool {
  let Ok(sig) = Signature::from_slice(raw_sig) else {
    return false;
  };
  sig.normalize_s().is_none()
}

pub fn normalize_low_s(raw_sig: &[u8; 64]) -> Result<[u8; 64], String> {
  let sig =
    Signature::from_slice(raw_sig).map_err(|err| format!("invalid P-256 signature: {err}"))?;
  let normalized = sig.normalize_s().unwrap_or(sig);
  let mut out = [0u8; 64];
  out.copy_from_slice(&normalized.to_bytes());
  Ok(out)
}

/// Construct the malleable high-S counterpart `(r, n - s)` from a canonical low-S signature.
pub fn malleate_to_high_s(raw_sig: &[u8; 64]) -> Result<[u8; 64], String> {
  let sig =
    Signature::from_slice(raw_sig).map_err(|err| format!("invalid P-256 signature: {err}"))?;
  let s_bytes = sig.s().to_bytes();
  let s_uint = U256::from_be_slice(&s_bytes);
  let s_primitive = Option::<ScalarPrimitive<NistP256>>::from(ScalarPrimitive::new(s_uint))
    .ok_or_else(|| "invalid P-256 scalar s".to_string())?;
  let s_scalar = Scalar::from(s_primitive);
  if bool::from(s_scalar.is_high()) {
    return Err("signature is already high-S".to_string());
  }
  let high_s = -s_scalar;
  if !bool::from(high_s.is_high()) {
    return Err("negated s is not high-S".to_string());
  }
  let mut out = [0u8; 64];
  out[..32].copy_from_slice(&raw_sig[..32]);
  out[32..].copy_from_slice(&high_s.to_bytes());
  Ok(out)
}

pub fn cggmp_signature_to_canonical_raw(
  signature: &cggmp24::Signature<Secp256r1>,
) -> Result<[u8; 64], String> {
  let mut raw = [0u8; 64];
  raw[..32].copy_from_slice(&signature.r.to_be_bytes());
  raw[32..].copy_from_slice(&signature.s.to_be_bytes());
  let canonical = normalize_low_s(&raw)?;
  if !is_canonical_low_s(&canonical) {
    return Err("normalized signature failed canonical low-S check".to_string());
  }
  Ok(canonical)
}

/// Verify a Tezos `tz3` operation signature with `p256` and explicit canonical low-S enforcement.
pub fn verify_with_p256(
  compressed_pk: &[u8; 33],
  unsigned_op: &[u8],
  raw_sig: &[u8; 64],
  watermark: Option<u8>,
  require_low_s: bool,
) -> Result<(), String> {
  if require_low_s && !is_canonical_low_s(raw_sig) {
    return Err("non-canonical high-S P-256 signature rejected".to_string());
  }
  let vk = VerifyingKey::from_sec1_bytes(compressed_pk)
    .map_err(|err| format!("invalid P-256 public key: {err}"))?;
  let sig = Signature::from_slice(raw_sig)
    .map_err(|err| format!("invalid P-256 signature bytes: {err}"))?;
  let digest = match watermark {
    Some(wm) => blake2b_256(&watermarked_bytes(wm, unsigned_op)),
    None => blake2b_256(unsigned_op),
  };
  vk.verify_prehash(&digest, &sig)
    .map_err(|err| format!("p256 prehash verification failed: {err}"))
}

/// Sign an unsigned Tezos operation with a reconstructed P-256 scalar (canonical low-S).
pub fn sign_exported_scalar(
  secret_scalar: &[u8; 32],
  unsigned_op: &[u8],
) -> Result<[u8; 64], String> {
  let signing_key = SigningKey::from_slice(secret_scalar)
    .map_err(|err| format!("invalid P-256 secret scalar: {err}"))?;
  let digest = blake2b_256(&watermarked_bytes(GENERIC_WATERMARK, unsigned_op));
  let (sig, _): (Signature, _) = signing_key
    .sign_prehash_recoverable(&digest)
    .map_err(|err| format!("p256 prehash signing failed: {err}"))?;
  let mut raw = [0u8; 64];
  raw.copy_from_slice(&sig.to_bytes());
  normalize_low_s(&raw)
}

pub fn hex_encode(bytes: &[u8]) -> String {
  let mut out = String::with_capacity(bytes.len() * 2);
  for byte in bytes {
    use std::fmt::Write;
    let _ = write!(&mut out, "{byte:02x}");
  }
  out
}

pub fn scalar_from_digest_for_check(digest: &[u8; 32]) -> Scalar {
  <Scalar as Reduce<U256>>::reduce_bytes(digest.into())
}
