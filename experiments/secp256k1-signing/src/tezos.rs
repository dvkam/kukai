use blake2::{
  digest::{consts::U32, Digest},
  Blake2b,
};
use cggmp24::{key_share::AnyKeyShare, suite::Secp256k1, DataToSign, KeyShare, Signature};
use rand_core::OsRng;

use crate::execution_id;

/// Tezos generic operation watermark (`0x03`), prepended before Blake2b-256 hashing.
pub const GENERIC_WATERMARK: u8 = 0x03;

/// Fake block hash matching `experiments/tezos-encoding/synthetic.json`.
pub const SYNTHETIC_BRANCH: [u8; 32] = [0x42; 32];

/// secp256k1 group order `n`.
pub const SECP256K1_ORDER: [u8; 32] = [
  0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xfe,
  0xba, 0xae, 0xdc, 0xe6, 0xaf, 0x48, 0xa0, 0x3b, 0xbf, 0xd2, 0x5e, 0x8c, 0xd0, 0x36, 0x41, 0x41,
];

/// Half of secp256k1 group order `floor(n / 2)`. Canonical Tezos secp256k1 signatures require `1 <= s <= n / 2`.
pub const SECP256K1_HALF_ORDER: [u8; 32] = [
  0x7f, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff,
  0x5d, 0x57, 0x6e, 0x73, 0x57, 0xa4, 0x50, 0x1d, 0xdf, 0xe9, 0x2f, 0x46, 0x68, 0x1b, 0x20, 0xa0,
];

pub type Blake2b256 = Blake2b<U32>;

pub fn watermark_operation(unsigned: &[u8], watermark: u8) -> Vec<u8> {
  let mut watermarked = Vec::with_capacity(1 + unsigned.len());
  watermarked.push(watermark);
  watermarked.extend_from_slice(unsigned);
  watermarked
}

pub fn tezos_digest(watermarked: &[u8]) -> [u8; 32] {
  let digest = Blake2b256::digest(watermarked);
  let mut output = [0u8; 32];
  output.copy_from_slice(&digest);
  output
}

pub fn tezos_data_to_sign(unsigned: &[u8]) -> DataToSign<Secp256k1> {
  let watermarked = watermark_operation(unsigned, GENERIC_WATERMARK);
  DataToSign::from_different_digest(Blake2b256::new_with_prefix(&watermarked))
}

pub fn threshold_sign_tezos(
  shares: &[KeyShare<Secp256k1>],
  unsigned: &[u8],
) -> Signature<Secp256k1> {
  let data = tezos_data_to_sign(unsigned);
  let id = execution_id();
  let indices: Vec<_> = shares.iter().map(|share| share.i).collect();
  let indices = &indices;
  let signature = round_based::sim::run_with_setup(shares, |i, party, key| async move {
    cggmp24::signing(cggmp24::ExecutionId::new(&id), i, indices, key)
      .sign(&mut OsRng, party, &data)
      .await
  })
  .unwrap()
  .expect_ok()
  .expect_eq();
  signature
    .verify(&shares[0].shared_public_key(), &data)
    .unwrap();
  signature
}

pub fn signature_to_64_bytes(signature: &Signature<Secp256k1>) -> [u8; 64] {
  let mut bytes = [0u8; 64];
  bytes[..32].copy_from_slice(&signature.r.to_be_bytes());
  bytes[32..].copy_from_slice(&signature.s.to_be_bytes());
  bytes
}

pub fn is_low_s(s: &[u8; 32]) -> bool {
  *s != [0u8; 32] && *s <= SECP256K1_HALF_ORDER
}

/// Compute the malleable counterpart `n - s` (big-endian) for a non-zero scalar `s < n`.
pub fn negate_s(s: &[u8; 32]) -> [u8; 32] {
  let mut out = [0u8; 32];
  let mut borrow = 0u16;
  for i in (0..32).rev() {
    let n_byte = u16::from(SECP256K1_ORDER[i]);
    let s_byte = u16::from(s[i]) + borrow;
    if n_byte >= s_byte {
      out[i] = (n_byte - s_byte) as u8;
      borrow = 0;
    } else {
      out[i] = (n_byte + 256 - s_byte) as u8;
      borrow = 1;
    }
  }
  assert_eq!(
    borrow, 0,
    "scalar must be strictly less than secp256k1 order"
  );
  out
}

/// Forge a synthetic U025 Tezos `tz2` reveal operation (counter 1, fee 500, gas 1500, storage 0, no proof).
pub fn forge_tz2_reveal(
  branch: [u8; 32],
  source_pkh: [u8; 20],
  compressed_pk: [u8; 33],
) -> Vec<u8> {
  let mut unsigned = Vec::with_capacity(95);
  unsigned.extend_from_slice(&branch);
  unsigned.extend_from_slice(&[107, 1]); // reveal tag (107) and tz2 source tag (1)
  unsigned.extend_from_slice(&source_pkh);
  unsigned.extend_from_slice(&[0xf4, 0x03]); // fee: 500 mutez
  unsigned.push(1); // counter: 1
  unsigned.extend_from_slice(&[0xdc, 0x0b]); // gas limit: 1,500
  unsigned.push(0); // storage limit: 0
  unsigned.push(1); // sppk public key tag (1)
  unsigned.extend_from_slice(&compressed_pk);
  unsigned.push(0); // absent proof flag (U025)
  unsigned
}

/// Forge a synthetic U025 Tezos `tz2` -> `tz1` transfer operation (counter 2, fee 500, gas 1500, storage 0, amount 1,000,000 mutez).
pub fn forge_tz2_transfer(
  branch: [u8; 32],
  source_pkh: [u8; 20],
  destination_tz1_pkh: [u8; 20],
) -> Vec<u8> {
  let mut unsigned = Vec::with_capacity(86);
  unsigned.extend_from_slice(&branch);
  unsigned.extend_from_slice(&[108, 1]); // transaction tag (108) and tz2 source tag (1)
  unsigned.extend_from_slice(&source_pkh);
  unsigned.extend_from_slice(&[0xf4, 0x03]); // fee: 500 mutez
  unsigned.push(2); // counter: 2 (follows reveal at counter 1)
  unsigned.extend_from_slice(&[0xdc, 0x0b]); // gas limit: 1,500
  unsigned.push(0); // storage limit: 0
  unsigned.extend_from_slice(&[0xc0, 0x84, 0x3d]); // amount: 1,000,000 mutez
  unsigned.extend_from_slice(&[0, 0]); // implicit contract, tz1 destination tag
  unsigned.extend_from_slice(&destination_tz1_pkh);
  unsigned.push(0); // absent parameters
  unsigned
}
