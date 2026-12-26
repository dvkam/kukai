use blake2::{
  digest::{
    consts::{U20, U32},
    Digest,
  },
  Blake2b,
};
use blst::{
  blst_bendian_from_scalar, blst_fr, blst_fr_add, blst_fr_eucl_inverse, blst_fr_from_scalar,
  blst_fr_from_uint64, blst_fr_mul, blst_fr_sub, blst_p1, blst_p1_add_or_double, blst_p1_cneg,
  blst_p1_compress, blst_p1_from_affine, blst_p1_in_g1, blst_p1_is_inf, blst_p1_uncompress,
  blst_p2, blst_p2_add_or_double, blst_p2_compress, blst_p2_from_affine, blst_p2_in_g2,
  blst_p2_is_inf, blst_p2_mult, blst_p2_uncompress, blst_scalar, blst_scalar_from_bendian,
  blst_scalar_from_fr, blst_sk_check, min_pk, BLST_ERROR,
};
use serde::{Deserialize, Serialize};
use zeroize::ZeroizeOnDrop;

/// Octez BLS12-381 MinPk operation-signature domain separation tag.
pub const SIGN_DST: &[u8] = b"BLS_SIG_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_";

/// Octez BLS12-381 MinPk reveal proof-of-possession domain separation tag.
pub const POP_DST: &[u8] = b"BLS_POP_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_";

/// Tezos generic manager-operation watermark (`0x03`).
pub const GENERIC_WATERMARK: u8 = 0x03;

/// Synthetic block hash matching `experiments/tezos-encoding/synthetic.json`.
pub const SYNTHETIC_BRANCH: [u8; 32] = [0x42; 32];

/// 1-based Shamir evaluation coordinates for the 2-of-3 reference harness.
pub const DEVICE: u16 = 1;
pub const SERVICE: u16 = 2;
pub const RECOVERY: u16 = 3;
pub const THRESHOLD: u16 = 2;
pub const PARTICIPANTS: u16 = 3;

/// Tezos Base58Check prefixes for BLS12-381 (`tz4` / `BLpk` / `BLsig` / `BLsk`).
pub const TZ4_PREFIX: [u8; 3] = [6, 161, 166];
pub const BLPK_PREFIX: [u8; 4] = [6, 149, 135, 204];
pub const BLSIG_PREFIX: [u8; 4] = [40, 171, 64, 207];
pub const BLSK_PREFIX: [u8; 4] = [3, 150, 192, 40];

/// Tezos Base58Check prefix for `tz1` (used for synthetic recipient/sender tests).
pub const TZ1_PREFIX: [u8; 3] = [6, 161, 159];

type Blake2b160 = Blake2b<U20>;
type Blake2b256 = Blake2b<U32>;

/// Trusted-dealer Shamir share for BLS12-381 arithmetic evaluation.
///
/// This is NOT a dealerless DKG protocol. It models 2-of-3 Lagrange threshold
/// signing and reconstruction over `blst 0.3.17` to evaluate Tezos `tz4`
/// compatibility, proof-of-possession, and offline exit independently of any
/// unvetted DKG candidate.
#[derive(Clone, Serialize, Deserialize, ZeroizeOnDrop)]
pub struct TrustedDealerShare {
  #[zeroize(skip)]
  pub index: u16,
  #[zeroize(skip)]
  pub threshold: u16,
  #[zeroize(skip)]
  pub participants: u16,
  pub share_be: [u8; 32],
  #[zeroize(skip)]
  pub group_pk_hex: String,
}

impl TrustedDealerShare {
  pub fn group_pk(&self) -> Result<[u8; 48], String> {
    let bytes =
      hex::decode(&self.group_pk_hex).map_err(|e| format!("invalid group_pk_hex: {e}"))?;
    bytes
      .try_into()
      .map_err(|_| "group_pk_hex must decode to 48 bytes".to_string())
  }
}

fn b58check_encode(prefix: &[u8], payload: &[u8]) -> String {
  let mut buf = Vec::with_capacity(prefix.len() + payload.len());
  buf.extend_from_slice(prefix);
  buf.extend_from_slice(payload);
  bs58::encode(buf).with_check().into_string()
}

fn b58check_decode_exact<const N: usize>(encoded: &str, prefix: &[u8]) -> Result<[u8; N], String> {
  let raw = bs58::decode(encoded)
    .with_check(None)
    .into_vec()
    .map_err(|e| format!("invalid Base58Check encoding: {e}"))?;
  if raw.len() != prefix.len() + N || !raw.starts_with(prefix) {
    return Err("unexpected Base58Check prefix or payload length".to_string());
  }
  raw[prefix.len()..]
    .try_into()
    .map_err(|_| "payload length mismatch".to_string())
}

pub fn encode_blpk(pk_bytes: &[u8; 48]) -> String {
  b58check_encode(&BLPK_PREFIX, pk_bytes)
}

pub fn decode_blpk(encoded: &str) -> Result<[u8; 48], String> {
  b58check_decode_exact::<48>(encoded, &BLPK_PREFIX)
}

pub fn pkh_from_blpk(pk_bytes: &[u8; 48]) -> [u8; 20] {
  let digest = Blake2b160::digest(pk_bytes);
  let mut out = [0u8; 20];
  out.copy_from_slice(&digest);
  out
}

pub fn encode_tz4(pkh: &[u8; 20]) -> String {
  b58check_encode(&TZ4_PREFIX, pkh)
}

pub fn decode_tz4(encoded: &str) -> Result<[u8; 20], String> {
  b58check_decode_exact::<20>(encoded, &TZ4_PREFIX)
}

pub fn decode_tz1(encoded: &str) -> Result<[u8; 20], String> {
  b58check_decode_exact::<20>(encoded, &TZ1_PREFIX)
}

pub fn encode_blsig(sig_bytes: &[u8; 96]) -> String {
  b58check_encode(&BLSIG_PREFIX, sig_bytes)
}

pub fn decode_blsig(encoded: &str) -> Result<[u8; 96], String> {
  b58check_decode_exact::<96>(encoded, &BLSIG_PREFIX)
}

/// Encode a 32-byte big-endian BLS12-381 scalar as Tezos `BLsk` (little-endian payload).
pub fn encode_blsk_from_be(sk_be: &[u8; 32]) -> String {
  let mut le = *sk_be;
  le.reverse();
  b58check_encode(&BLSK_PREFIX, &le)
}

/// Decode a Tezos `BLsk` (little-endian payload) to a 32-byte big-endian `blst` scalar.
pub fn decode_blsk_to_be(encoded: &str) -> Result<[u8; 32], String> {
  let mut bytes = b58check_decode_exact::<32>(encoded, &BLSK_PREFIX)?;
  bytes.reverse();
  Ok(bytes)
}

pub fn watermark_operation(unsigned: &[u8], watermark: u8) -> Vec<u8> {
  let mut out = Vec::with_capacity(1 + unsigned.len());
  out.push(watermark);
  out.extend_from_slice(unsigned);
  out
}

/// Blake2b-256 digest helper used only for negative controls proving Tezos `tz4`
/// signs raw `[0x03 || unsigned_op]` rather than a Blake2b-256 prehash.
pub fn blake2b_256(data: &[u8]) -> [u8; 32] {
  let digest = Blake2b256::digest(data);
  let mut out = [0u8; 32];
  out.copy_from_slice(&digest);
  out
}

/// Forge a synthetic U025 Tezos `tz4` reveal WITH a 96-byte proof of possession (210 bytes).
pub fn forge_tz4_reveal_with_proof(
  branch: [u8; 32],
  source_pkh: [u8; 20],
  compressed_pk: [u8; 48],
  proof: [u8; 96],
) -> Vec<u8> {
  let mut unsigned = Vec::with_capacity(210);
  unsigned.extend_from_slice(&branch);
  unsigned.extend_from_slice(&[107, 3]); // reveal tag (107), tz4 source tag (3)
  unsigned.extend_from_slice(&source_pkh);
  unsigned.extend_from_slice(&[0xf4, 0x03]); // fee: 500 mutez
  unsigned.push(1); // counter: 1
  unsigned.extend_from_slice(&[0xdc, 0x0b]); // gas limit: 1,500
  unsigned.push(0); // storage limit: 0
  unsigned.push(3); // BLpk public key tag (3)
  unsigned.extend_from_slice(&compressed_pk);
  unsigned.push(0xff); // present proof flag
  unsigned.extend_from_slice(&96_u32.to_be_bytes()); // proof byte length
  unsigned.extend_from_slice(&proof);
  unsigned
}

/// Forge a synthetic U025 Tezos `tz4` reveal WITHOUT a proof field (110 bytes, negative control).
pub fn forge_tz4_reveal_without_proof(
  branch: [u8; 32],
  source_pkh: [u8; 20],
  compressed_pk: [u8; 48],
) -> Vec<u8> {
  let mut unsigned = Vec::with_capacity(110);
  unsigned.extend_from_slice(&branch);
  unsigned.extend_from_slice(&[107, 3]); // reveal tag (107), tz4 source tag (3)
  unsigned.extend_from_slice(&source_pkh);
  unsigned.extend_from_slice(&[0xf4, 0x03]); // fee: 500 mutez
  unsigned.push(1); // counter: 1
  unsigned.extend_from_slice(&[0xdc, 0x0b]); // gas limit: 1,500
  unsigned.push(0); // storage limit: 0
  unsigned.push(3); // BLpk public key tag (3)
  unsigned.extend_from_slice(&compressed_pk);
  unsigned.push(0x00); // absent proof flag (rejected by Octez U025 validation)
  unsigned
}

/// Forge a synthetic U025 Tezos `tz4` -> `tz1` transfer (86 bytes, counter 2).
pub fn forge_tz4_transfer(
  branch: [u8; 32],
  source_pkh: [u8; 20],
  destination_tz1_pkh: [u8; 20],
) -> Vec<u8> {
  let mut unsigned = Vec::with_capacity(86);
  unsigned.extend_from_slice(&branch);
  unsigned.extend_from_slice(&[108, 3]); // transaction tag (108), tz4 source tag (3)
  unsigned.extend_from_slice(&source_pkh);
  unsigned.extend_from_slice(&[0xf4, 0x03]); // fee: 500 mutez
  unsigned.push(2); // counter: 2
  unsigned.extend_from_slice(&[0xdc, 0x0b]); // gas limit: 1,500
  unsigned.push(0); // storage limit: 0
  unsigned.extend_from_slice(&[0xc0, 0x84, 0x3d]); // amount: 1,000,000 mutez
  unsigned.extend_from_slice(&[0, 0]); // implicit contract, tz1 destination tag
  unsigned.extend_from_slice(&destination_tz1_pkh);
  unsigned.push(0); // absent parameters
  unsigned
}

/// Forge a synthetic U025 Tezos `tz1` -> `tz4` recipient transfer (86 bytes, counter 1).
pub fn forge_tz1_to_tz4_transfer(
  branch: [u8; 32],
  source_tz1_pkh: [u8; 20],
  destination_tz4_pkh: [u8; 20],
) -> Vec<u8> {
  let mut unsigned = Vec::with_capacity(86);
  unsigned.extend_from_slice(&branch);
  unsigned.extend_from_slice(&[108, 0]); // transaction tag (108), tz1 source tag (0)
  unsigned.extend_from_slice(&source_tz1_pkh);
  unsigned.extend_from_slice(&[0xf4, 0x03]); // fee: 500 mutez
  unsigned.push(1); // counter: 1
  unsigned.extend_from_slice(&[0xdc, 0x0b]); // gas limit: 1,500
  unsigned.push(0); // storage limit: 0
  unsigned.extend_from_slice(&[0xc0, 0x84, 0x3d]); // amount: 1,000,000 mutez
  unsigned.extend_from_slice(&[0, 3]); // implicit contract, tz4 destination tag (3)
  unsigned.extend_from_slice(&destination_tz4_pkh);
  unsigned.push(0); // absent parameters
  unsigned
}

fn scalar_from_be(be: &[u8; 32]) -> Result<blst_scalar, String> {
  let mut scalar = blst_scalar::default();
  // SAFETY: `be` is a valid 32-byte array and `scalar` is an initialized out-pointer.
  unsafe {
    blst_scalar_from_bendian(&mut scalar, be.as_ptr());
    if !blst_sk_check(&scalar) {
      return Err("scalar is zero or >= BLS12-381 subgroup order".to_string());
    }
  }
  Ok(scalar)
}

fn fr_from_be(be: &[u8; 32]) -> Result<blst_fr, String> {
  let scalar = scalar_from_be(be)?;
  let mut fr = blst_fr::default();
  // SAFETY: `scalar` is a valid BLS12-381 scalar and `fr` is an initialized out-pointer.
  unsafe {
    blst_fr_from_scalar(&mut fr, &scalar);
  }
  Ok(fr)
}

fn fr_to_be(fr: &blst_fr) -> Result<[u8; 32], String> {
  let mut scalar = blst_scalar::default();
  let mut out = [0u8; 32];
  // SAFETY: `fr`, `scalar`, and `out` are valid initialized buffers of exact expected size.
  unsafe {
    blst_scalar_from_fr(&mut scalar, fr);
    if !blst_sk_check(&scalar) {
      return Err("resulting scalar is zero".to_string());
    }
    blst_bendian_from_scalar(out.as_mut_ptr(), &scalar);
  }
  Ok(out)
}

fn fr_from_u64(v: u64) -> blst_fr {
  let limbs = [v, 0, 0, 0];
  let mut fr = blst_fr::default();
  // SAFETY: `limbs` has 4 `u64` elements as required by `blst_fr_from_uint64`.
  unsafe {
    blst_fr_from_uint64(&mut fr, limbs.as_ptr());
  }
  fr
}

fn lagrange_coefficients_at_zero(indices: &[u16]) -> Result<Vec<blst_fr>, String> {
  if indices.len() < usize::from(THRESHOLD) {
    return Err("fewer than threshold participants".to_string());
  }
  for (i, &x_i) in indices.iter().enumerate() {
    if x_i == 0 {
      return Err("participant index must be non-zero".to_string());
    }
    if indices[i + 1..].contains(&x_i) {
      return Err("duplicate participant index".to_string());
    }
  }

  let mut lambdas = Vec::with_capacity(indices.len());
  for &x_i in indices {
    let mut num = fr_from_u64(1);
    let mut den = fr_from_u64(1);
    let fr_i = fr_from_u64(u64::from(x_i));
    for &x_j in indices {
      if x_i == x_j {
        continue;
      }
      let fr_j = fr_from_u64(u64::from(x_j));
      // Evaluate L_i(0) = prod_{j != i} (x_j / (x_j - x_i)).
      let mut diff = blst_fr::default();
      // SAFETY: All operands are initialized `blst_fr` values.
      unsafe {
        blst_fr_sub(&mut diff, &fr_j, &fr_i);
        let next_num = num;
        blst_fr_mul(&mut num, &next_num, &fr_j);
        let next_den = den;
        blst_fr_mul(&mut den, &next_den, &diff);
      }
    }
    let mut den_inv = blst_fr::default();
    let mut lambda = blst_fr::default();
    // SAFETY: `den` is non-zero because all indices are distinct.
    unsafe {
      blst_fr_eucl_inverse(&mut den_inv, &den);
      blst_fr_mul(&mut lambda, &num, &den_inv);
    }
    lambdas.push(lambda);
  }
  Ok(lambdas)
}

pub fn pk_from_sk_be(sk_be: &[u8; 32]) -> Result<[u8; 48], String> {
  let sk =
    min_pk::SecretKey::from_bytes(sk_be).map_err(|e| format!("invalid secret key: {e:?}"))?;
  Ok(sk.sk_to_pk().to_bytes())
}

pub fn sign_with_dst_full_key(
  sk_be: &[u8; 32],
  message: &[u8],
  dst: &[u8],
) -> Result<[u8; 96], String> {
  let sk =
    min_pk::SecretKey::from_bytes(sk_be).map_err(|e| format!("invalid secret key: {e:?}"))?;
  Ok(sk.sign(message, dst, &[]).to_bytes())
}

pub fn sign_operation_full_key(sk_be: &[u8; 32], watermarked: &[u8]) -> Result<[u8; 96], String> {
  sign_with_dst_full_key(sk_be, watermarked, SIGN_DST)
}

pub fn sign_pop_full_key(sk_be: &[u8; 32], pk_bytes: &[u8; 48]) -> Result<[u8; 96], String> {
  sign_with_dst_full_key(sk_be, pk_bytes, POP_DST)
}

pub fn verify_with_dst(
  pk_bytes: &[u8; 48],
  message: &[u8],
  dst: &[u8],
  sig_bytes: &[u8; 96],
) -> bool {
  let Ok(pk) = min_pk::PublicKey::key_validate(pk_bytes) else {
    return false;
  };
  let Ok(sig) = min_pk::Signature::sig_validate(sig_bytes, true) else {
    return false;
  };
  sig.verify(true, message, dst, &[], &pk, true) == BLST_ERROR::BLST_SUCCESS
}

pub fn verify_operation_signature(
  pk_bytes: &[u8; 48],
  watermarked: &[u8],
  sig_bytes: &[u8; 96],
) -> bool {
  verify_with_dst(pk_bytes, watermarked, SIGN_DST, sig_bytes)
}

pub fn verify_pop(pk_bytes: &[u8; 48], proof_bytes: &[u8; 96]) -> bool {
  verify_with_dst(pk_bytes, pk_bytes, POP_DST, proof_bytes)
}

/// Check the source, key and proof of possession of a reveal in the synthetic layout above, as
/// Octez U025 does before it applies a `tz4` reveal.
pub fn check_tz4_reveal(unsigned: &[u8]) -> Result<(), String> {
  if unsigned.len() < 110 || unsigned[32..34] != [107, 3] || unsigned[60] != 3 {
    return Err("not a tz4 reveal in the synthetic layout".to_string());
  }
  let pk: [u8; 48] = unsigned[61..109].try_into().unwrap();
  if unsigned[34..54] != pkh_from_blpk(&pk) {
    return Err("revealed key does not match the source".to_string());
  }
  let proof = match &unsigned[109..] {
    [0x00] => return Err("missing proof of possession".to_string()),
    [0xff, 0, 0, 0, 96, proof @ ..] => proof.try_into().map_err(|_| "wrong proof length")?,
    _ => return Err("malformed proof field".to_string()),
  };
  if !verify_pop(&pk, proof) {
    return Err("invalid proof of possession".to_string());
  }
  Ok(())
}

/// Generate a fresh random non-zero BLS12-381 scalar via `blst::min_pk::SecretKey::key_gen`.
pub fn random_scalar_be(rng: &mut impl rand::RngCore) -> Result<[u8; 32], String> {
  let mut ikm = [0u8; 32];
  rng.fill_bytes(&mut ikm);
  let sk = min_pk::SecretKey::key_gen(&ikm, &[]).map_err(|e| format!("key_gen failed: {e:?}"))?;
  Ok(sk.to_bytes())
}

/// Trusted-dealer 2-of-3 Shamir split over BLS12-381 `Fr`: `f(x) = a0 + a1 * x` for `x in {1, 2, 3}`.
pub fn trusted_dealer_split(
  secret_be: &[u8; 32],
  slope_be: &[u8; 32],
) -> Result<Vec<TrustedDealerShare>, String> {
  let a0 = fr_from_be(secret_be)?;
  let a1 = fr_from_be(slope_be)?;
  let group_pk = pk_from_sk_be(secret_be)?;
  let group_pk_hex = hex::encode(group_pk);

  let mut shares = Vec::with_capacity(usize::from(PARTICIPANTS));
  for index in [DEVICE, SERVICE, RECOVERY] {
    let x = fr_from_u64(u64::from(index));
    let mut term = blst_fr::default();
    let mut y = blst_fr::default();
    // SAFETY: All operands are valid initialized `blst_fr` values.
    unsafe {
      blst_fr_mul(&mut term, &a1, &x);
      blst_fr_add(&mut y, &a0, &term);
    }
    let share_be = fr_to_be(&y)?;
    shares.push(TrustedDealerShare {
      index,
      threshold: THRESHOLD,
      participants: PARTICIPANTS,
      share_be,
      group_pk_hex: group_pk_hex.clone(),
    });
  }
  Ok(shares)
}

pub fn partial_sign(
  share: &TrustedDealerShare,
  message: &[u8],
  dst: &[u8],
) -> Result<(u16, [u8; 96]), String> {
  let sig = sign_with_dst_full_key(&share.share_be, message, dst)?;
  Ok((share.index, sig))
}

/// Combine threshold G2 partial signatures via Lagrange interpolation at `x = 0`.
pub fn combine_partial_signatures(partials: &[(u16, [u8; 96])]) -> Result<[u8; 96], String> {
  let indices: Vec<u16> = partials.iter().map(|(i, _)| *i).collect();
  let lambdas = lagrange_coefficients_at_zero(&indices)?;

  let mut acc = blst_p2::default();
  let mut first = true;
  for ((_, sig_bytes), lambda) in partials.iter().zip(lambdas.iter()) {
    // Reject invalid points or points outside the prime-order G2 subgroup.
    min_pk::Signature::sig_validate(sig_bytes, true)
      .map_err(|e| format!("invalid partial G2 signature: {e:?}"))?;

    let mut aff = blst::blst_p2_affine::default();
    let mut point = blst_p2::default();
    let mut scalar = blst_scalar::default();
    let mut scaled = blst_p2::default();
    // SAFETY: `sig_bytes` is a validated 96-byte compressed G2 point; all structs are initialized.
    unsafe {
      let err = blst_p2_uncompress(&mut aff, sig_bytes.as_ptr());
      if err != BLST_ERROR::BLST_SUCCESS {
        return Err(format!("p2 uncompress failed: {err:?}"));
      }
      blst_p2_from_affine(&mut point, &aff);
      if !blst_p2_in_g2(&point) || blst_p2_is_inf(&point) {
        return Err("partial signature outside prime-order G2 subgroup".to_string());
      }
      blst_scalar_from_fr(&mut scalar, lambda);
      blst_p2_mult(&mut scaled, &point, scalar.b.as_ptr(), 255);
      if first {
        acc = scaled;
        first = false;
      } else {
        let prev = acc;
        blst_p2_add_or_double(&mut acc, &prev, &scaled);
      }
    }
  }

  let mut out = [0u8; 96];
  // SAFETY: `acc` is a valid G2 point and `out` is a 96-byte buffer.
  unsafe {
    if blst_p2_is_inf(&acc) {
      return Err("combined signature is point at infinity".to_string());
    }
    blst_p2_compress(out.as_mut_ptr(), &acc);
  }
  Ok(out)
}

/// Reconstruct the group 32-byte big-endian secret scalar from a quorum of shares.
pub fn reconstruct_secret_be(shares: &[TrustedDealerShare]) -> Result<[u8; 32], String> {
  if shares.len() < usize::from(THRESHOLD) {
    return Err("fewer than threshold shares".to_string());
  }
  let expected_pk = shares[0].group_pk()?;
  for share in shares.iter().skip(1) {
    if share.group_pk()? != expected_pk {
      return Err("retained shares represent different keys".to_string());
    }
  }
  let indices: Vec<u16> = shares.iter().map(|s| s.index).collect();
  let lambdas = lagrange_coefficients_at_zero(&indices)?;

  let mut acc = fr_from_u64(0);
  for (share, lambda) in shares.iter().zip(lambdas.iter()) {
    let y_i = fr_from_be(&share.share_be)?;
    let mut term = blst_fr::default();
    // SAFETY: All operands are valid initialized `blst_fr` values.
    unsafe {
      blst_fr_mul(&mut term, &y_i, lambda);
      let prev = acc;
      blst_fr_add(&mut acc, &prev, &term);
    }
  }
  let secret_be = fr_to_be(&acc)?;
  if pk_from_sk_be(&secret_be)? != expected_pk {
    return Err("reconstructed key differs from expected public key".to_string());
  }
  Ok(secret_be)
}

fn uncompress_g1(pk_bytes: &[u8; 48]) -> Result<blst_p1, String> {
  min_pk::PublicKey::key_validate(pk_bytes).map_err(|e| format!("invalid G1 public key: {e:?}"))?;
  let mut aff = blst::blst_p1_affine::default();
  let mut point = blst_p1::default();
  // SAFETY: `pk_bytes` is a validated 48-byte compressed G1 point.
  unsafe {
    let err = blst_p1_uncompress(&mut aff, pk_bytes.as_ptr());
    if err != BLST_ERROR::BLST_SUCCESS {
      return Err(format!("p1 uncompress failed: {err:?}"));
    }
    blst_p1_from_affine(&mut point, &aff);
    if !blst_p1_in_g1(&point) || blst_p1_is_inf(&point) {
      return Err("point outside prime-order G1 subgroup".to_string());
    }
  }
  Ok(point)
}

/// Compute a rogue G1 public key `pk_rogue = [attacker_sk] G1 - honest_pk`.
///
/// Without proof-of-possession enforcement, `honest_pk + pk_rogue == [attacker_sk] G1`,
/// allowing the attacker to forge aggregate signatures for any message without knowing
/// `honest_sk` or the discrete log of `pk_rogue`.
pub fn compute_rogue_public_key(
  honest_pk: &[u8; 48],
  attacker_sk_be: &[u8; 32],
) -> Result<[u8; 48], String> {
  let mut neg_honest = uncompress_g1(honest_pk)?;
  let attacker_pk = pk_from_sk_be(attacker_sk_be)?;
  let attacker_point = uncompress_g1(&attacker_pk)?;
  let mut rogue = blst_p1::default();
  let mut out = [0u8; 48];
  // SAFETY: Both points are validated prime-order G1 points.
  unsafe {
    blst_p1_cneg(&mut neg_honest, true);
    blst_p1_add_or_double(&mut rogue, &attacker_point, &neg_honest);
    if blst_p1_is_inf(&rogue) {
      return Err("rogue key collapsed to infinity".to_string());
    }
    blst_p1_compress(out.as_mut_ptr(), &rogue);
  }
  Ok(out)
}

/// Aggregate G1 public keys by point addition (`pk_1 + pk_2 + ...`).
pub fn aggregate_public_keys(pks: &[[u8; 48]]) -> Result<[u8; 48], String> {
  if pks.is_empty() {
    return Err("cannot aggregate empty public key list".to_string());
  }
  let mut acc = uncompress_g1(&pks[0])?;
  for pk in &pks[1..] {
    let point = uncompress_g1(pk)?;
    // SAFETY: Both points are validated prime-order G1 points.
    unsafe {
      let prev = acc;
      blst_p1_add_or_double(&mut acc, &prev, &point);
    }
  }
  let mut out = [0u8; 48];
  // SAFETY: `acc` is a valid G1 point and `out` is a 48-byte buffer.
  unsafe {
    if blst_p1_is_inf(&acc) {
      return Err("aggregate public key is point at infinity".to_string());
    }
    blst_p1_compress(out.as_mut_ptr(), &acc);
  }
  Ok(out)
}
