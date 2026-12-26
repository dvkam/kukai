use std::time::Instant;

use cggmp24::{
  generic_ec::{curves::Secp256k1 as Secp256k1Curve, Point},
  key_share::{reconstruct_secret_key, AnyKeyShare},
  suite::Secp256k1,
  KeyShare,
};
use k256::ecdsa::{
  signature::hazmat::{PrehashSigner, PrehashVerifier},
  Signature as K256Signature, SigningKey, VerifyingKey,
};
use rand_core::OsRng;
use tezos_crypto_rs::{
  hash::{
    ContractTz1Hash, ContractTz2Hash, Ed25519Signature, HashTrait, P256Signature,
    PublicKeySecp256k1, Secp256k1Signature,
  },
  PublicKeySignatureVerifier, PublicKeyWithHash,
};
use wallet_secp256k1_signing_experiment::{
  complete_key_shares, dkg, execution_id,
  tezos::{
    forge_tz2_reveal, forge_tz2_transfer, is_low_s, negate_s, signature_to_64_bytes,
    tezos_data_to_sign, tezos_digest, threshold_sign_tezos, watermark_operation, GENERIC_WATERMARK,
    SECP256K1_HALF_ORDER, SYNTHETIC_BRANCH,
  },
};

const DESTINATION_TZ1: &str = "tz1YW31pcYhHMacKHZbZUTBVXXTptpDKLUEK";

fn complete_tz2_dkg() -> Vec<KeyShare<Secp256k1>> {
  let started = Instant::now();
  let cores = dkg();
  eprintln!("phase=tz2_dkg elapsed_ms={}", started.elapsed().as_millis());
  let started = Instant::now();
  let primes: Vec<_> = std::thread::scope(|scope| {
    let workers: Vec<_> = (0..3)
      .map(|_| scope.spawn(|| cggmp24::PregeneratedPrimes::generate(&mut OsRng)))
      .collect();
    workers.into_iter().map(|w| w.join().unwrap()).collect()
  });
  eprintln!(
    "phase=tz2_safe_primes elapsed_ms={}",
    started.elapsed().as_millis()
  );
  let started = Instant::now();
  let shares = complete_key_shares(cores, primes);
  eprintln!(
    "phase=tz2_auxiliary elapsed_ms={}",
    started.elapsed().as_millis()
  );
  shares
}

fn compressed_public_key(point: &Point<Secp256k1Curve>) -> [u8; 33] {
  let bytes = point.to_bytes(true);
  let mut compressed = [0u8; 33];
  compressed.copy_from_slice(&bytes);
  compressed
}

fn mutate_b58check_tail(encoded: &str) -> String {
  let mut chars: Vec<char> = encoded.chars().collect();
  let last = chars.last_mut().expect("non-empty Base58Check string");
  *last = if *last == '1' { '2' } else { '1' };
  chars.into_iter().collect()
}

fn assert_valid_tz2_signature(
  pk: &PublicKeySecp256k1,
  k256_pk: &VerifyingKey,
  unsigned: &[u8],
  raw64: &[u8; 64],
) {
  let s: [u8; 32] = raw64[32..].try_into().unwrap();
  assert!(
    is_low_s(&s),
    "Tezos secp256k1 signature must use canonical low-S"
  );

  let spsig = Secp256k1Signature::try_from_bytes(raw64).unwrap();
  let spsig_b58 = spsig.to_b58check();
  assert!(spsig_b58.starts_with("spsig1"));
  assert_eq!(
    Secp256k1Signature::from_b58check(&spsig_b58)
      .unwrap()
      .as_ref(),
    raw64.as_slice()
  );

  let watermarked = watermark_operation(unsigned, GENERIC_WATERMARK);
  assert!(
    pk.verify_signature(&spsig, &watermarked).unwrap(),
    "tezos_crypto_rs must verify watermarked tz2 signature"
  );

  let digest = tezos_digest(&watermarked);
  let k256_sig = K256Signature::from_slice(raw64).unwrap();
  k256_pk
    .verify_prehash(&digest, &k256_sig)
    .expect("k256 must verify Blake2b-256 prehash");
}

#[test]
fn low_s_bound_is_exactly_half_the_group_order() {
  assert!(is_low_s(&SECP256K1_HALF_ORDER));
  // The order is odd, so negating floor(n / 2) gives the smallest high-S value.
  assert!(!is_low_s(&negate_s(&SECP256K1_HALF_ORDER)));
  assert!(!is_low_s(&[0; 32]));
}

#[test]
fn tz2_key_separation_encoding_and_independent_exit_reconstruction() {
  // Generate two distinct 2-of-3 keys: one for Tezos tz2 and a separate key for EVM.
  let mut tz2_shares = dkg();
  let mut evm_shares = dkg();
  let tz2_point = tz2_shares[0].shared_public_key();
  let evm_point = evm_shares[0].shared_public_key();
  assert_ne!(
    tz2_point, evm_point,
    "Tezos tz2 key must be distinct from EVM key"
  );

  let tz2_compressed = compressed_public_key(&tz2_point);
  let evm_compressed = compressed_public_key(&evm_point);
  let tz2_sppk = PublicKeySecp256k1::try_from_bytes(&tz2_compressed).unwrap();
  let evm_sppk = PublicKeySecp256k1::try_from_bytes(&evm_compressed).unwrap();
  assert!(tz2_sppk.to_b58check().starts_with("sppk"));
  assert_ne!(tz2_sppk.to_b58check(), evm_sppk.to_b58check());

  let tz2_pkh: ContractTz2Hash = tz2_sppk.pk_hash();
  let tz2_address = tz2_pkh.to_b58check();
  assert!(tz2_address.starts_with("tz2"));
  assert_eq!(
    ContractTz2Hash::from_b58check(&tz2_address)
      .unwrap()
      .as_ref(),
    tz2_pkh.as_ref()
  );

  // Drop service shares (index 1); retain only device (0) and recovery (2).
  drop(tz2_shares.remove(1));
  drop(evm_shares.remove(1));

  // Cross-key / insufficient / duplicate share reconstruction refusals.
  assert!(reconstruct_secret_key(&[tz2_shares[0].clone()]).is_err());
  assert!(reconstruct_secret_key(&[tz2_shares[1].clone()]).is_err());
  assert!(reconstruct_secret_key(&[tz2_shares[0].clone(), tz2_shares[0].clone()]).is_err());
  assert!(reconstruct_secret_key(&[tz2_shares[0].clone(), evm_shares[1].clone()]).is_err());

  // Reconstruct Tezos tz2 key and EVM key independently in memory.
  let tz2_secret = reconstruct_secret_key(&tz2_shares).unwrap();
  assert_eq!(Point::generator() * &tz2_secret, tz2_point);
  let tz2_signing_key = SigningKey::from_slice(&tz2_secret.as_ref().to_be_bytes()).unwrap();
  let tz2_verifying_key = VerifyingKey::from_sec1_bytes(&tz2_compressed).unwrap();
  assert_eq!(tz2_signing_key.verifying_key(), &tz2_verifying_key);

  let evm_secret = reconstruct_secret_key(&evm_shares).unwrap();
  let evm_signing_key = SigningKey::from_slice(&evm_secret.as_ref().to_be_bytes()).unwrap();
  let evm_verifying_key = VerifyingKey::from_sec1_bytes(&evm_compressed).unwrap();

  let source_pkh: [u8; 20] = tz2_pkh.as_ref().try_into().unwrap();
  let dest_pkh: [u8; 20] = ContractTz1Hash::from_b58check(DESTINATION_TZ1)
    .unwrap()
    .as_ref()
    .try_into()
    .unwrap();
  let reveal = forge_tz2_reveal(SYNTHETIC_BRANCH, source_pkh, tz2_compressed);
  let transfer = forge_tz2_transfer(SYNTHETIC_BRANCH, source_pkh, dest_pkh);
  assert_eq!(reveal.len(), 95);
  assert_eq!(transfer.len(), 86);

  for unsigned in [&reveal, &transfer] {
    let watermarked = watermark_operation(unsigned, GENERIC_WATERMARK);
    let digest = tezos_digest(&watermarked);
    let k256_sig: K256Signature = tz2_signing_key.sign_prehash(&digest).unwrap();
    let raw64: [u8; 64] = k256_sig.to_bytes().into();
    assert_valid_tz2_signature(&tz2_sppk, &tz2_verifying_key, unsigned, &raw64);

    // Negative control: wrong watermarks and missing watermark.
    let spsig = Secp256k1Signature::try_from_bytes(&raw64).unwrap();
    for bad_watermark in [0x02u8, 0x05u8] {
      let bad_watermarked = watermark_operation(unsigned, bad_watermark);
      assert!(!tz2_sppk.verify_signature(&spsig, &bad_watermarked).unwrap());
      assert!(tz2_verifying_key
        .verify_prehash(&tezos_digest(&bad_watermarked), &k256_sig)
        .is_err());
    }
    assert!(!tz2_sppk.verify_signature(&spsig, unsigned).unwrap());
    assert!(tz2_verifying_key
      .verify_prehash(&tezos_digest(unsigned), &k256_sig)
      .is_err());

    // Negative control: malleable high-S counterpart (r, n - s).
    // k256 and Octez/Taquito reject high-S, whereas tezos_crypto_rs 0.6.0's pure-Rust
    // libsecp256k1 0.7.2 accepts high-S; callers must enforce low-S explicitly.
    let low_s: [u8; 32] = raw64[32..].try_into().unwrap();
    let high_s = negate_s(&low_s);
    assert!(!is_low_s(&high_s));
    let mut high_s_raw = raw64;
    high_s_raw[32..].copy_from_slice(&high_s);
    let high_s_k256 = K256Signature::from_slice(&high_s_raw).unwrap();
    assert!(
      tz2_verifying_key
        .verify_prehash(&digest, &high_s_k256)
        .is_err(),
      "k256 must reject malleable high-S signature"
    );
    let high_s_spsig = Secp256k1Signature::try_from_bytes(&high_s_raw).unwrap();
    assert!(
      tz2_sppk
        .verify_signature(&high_s_spsig, &watermarked)
        .unwrap(),
      "empirical control: tezos_crypto_rs 0.6.0 does not reject high-S on its own"
    );

    // Negative control: cross-key / EVM-key separation.
    assert!(!evm_sppk.verify_signature(&spsig, &watermarked).unwrap());
    assert!(evm_verifying_key
      .verify_prehash(&digest, &k256_sig)
      .is_err());
    let evm_sig: K256Signature = evm_signing_key.sign_prehash(&digest).unwrap();
    let evm_raw64: [u8; 64] = evm_sig.to_bytes().into();
    let evm_spsig = Secp256k1Signature::try_from_bytes(&evm_raw64).unwrap();
    assert!(evm_sppk.verify_signature(&evm_spsig, &watermarked).unwrap());
    assert!(!tz2_sppk.verify_signature(&evm_spsig, &watermarked).unwrap());
    assert!(tz2_verifying_key.verify_prehash(&digest, &evm_sig).is_err());

    // Negative control: corrupted Base58Check prefix and checksum.
    let edsig = Ed25519Signature::try_from_bytes(&raw64)
      .unwrap()
      .to_b58check();
    let p2sig = P256Signature::try_from_bytes(&raw64).unwrap().to_b58check();
    assert!(Secp256k1Signature::from_b58check(&edsig).is_err());
    assert!(Secp256k1Signature::from_b58check(&p2sig).is_err());
    assert!(
      Secp256k1Signature::from_b58check(&mutate_b58check_tail(&spsig.to_b58check())).is_err()
    );
    assert!(
      PublicKeySecp256k1::from_b58check(&mutate_b58check_tail(&tz2_sppk.to_b58check())).is_err()
    );
    assert!(ContractTz2Hash::from_b58check(&mutate_b58check_tail(&tz2_address)).is_err());

    // Negative control: tampered operation bytes.
    let mut tampered = unsigned.clone();
    let last_idx = tampered.len() - 2;
    tampered[last_idx] ^= 0x01;
    let tampered_watermarked = watermark_operation(&tampered, GENERIC_WATERMARK);
    assert!(!tz2_sppk
      .verify_signature(&spsig, &tampered_watermarked)
      .unwrap());
    assert!(tz2_verifying_key
      .verify_prehash(&tezos_digest(&tampered_watermarked), &k256_sig)
      .is_err());
  }
}

#[test]
fn user_quorum_threshold_signs_tz2_reveal_transfer_and_survives_backup_restore() {
  // Complete dealerless setup for a dedicated Tezos tz2 key.
  let mut shares = complete_tz2_dkg();
  let tz2_point = shares[0].shared_public_key();
  let tz2_compressed = compressed_public_key(&tz2_point);
  let tz2_sppk = PublicKeySecp256k1::try_from_bytes(&tz2_compressed).unwrap();
  let tz2_pkh: ContractTz2Hash = tz2_sppk.pk_hash();
  let tz2_verifying_key = VerifyingKey::from_sec1_bytes(&tz2_compressed).unwrap();

  // Separate EVM key for cross-key verification control.
  let evm_shares = dkg();
  let evm_compressed = compressed_public_key(&evm_shares[0].shared_public_key());
  let evm_sppk = PublicKeySecp256k1::try_from_bytes(&evm_compressed).unwrap();
  assert_ne!(tz2_sppk.to_b58check(), evm_sppk.to_b58check());

  let source_pkh: [u8; 20] = tz2_pkh.as_ref().try_into().unwrap();
  let dest_pkh: [u8; 20] = ContractTz1Hash::from_b58check(DESTINATION_TZ1)
    .unwrap()
    .as_ref()
    .try_into()
    .unwrap();
  let reveal = forge_tz2_reveal(SYNTHETIC_BRANCH, source_pkh, tz2_compressed);
  let transfer = forge_tz2_transfer(SYNTHETIC_BRANCH, source_pkh, dest_pkh);

  // Single participant alone must not produce a threshold signature.
  for key in &shares {
    let id = execution_id();
    let data = tezos_data_to_sign(&transfer);
    let rejected = round_based::sim::run(1, |i, party| async move {
      cggmp24::signing(cggmp24::ExecutionId::new(&id), i, &[key.i], key)
        .sign(&mut OsRng, party, &data)
        .await
    })
    .unwrap()
    .into_vec();
    assert_eq!(rejected.len(), 1);
    assert!(rejected[0].is_err());
  }

  // Drop service share (index 1); retain only device (0) and recovery (2).
  drop(shares.remove(1));

  // Threshold-sign reveal and transfer with CGGMP24 using Blake2b-256 over 0x03 || unsigned.
  for (label, unsigned) in [("reveal", &reveal), ("transfer", &transfer)] {
    let started = Instant::now();
    let threshold_sig = threshold_sign_tezos(&shares, unsigned);
    eprintln!(
      "phase=tz2_threshold_sign op={label} elapsed_ms={}",
      started.elapsed().as_millis()
    );
    let raw64 = signature_to_64_bytes(&threshold_sig);
    assert_valid_tz2_signature(&tz2_sppk, &tz2_verifying_key, unsigned, &raw64);

    // Separate EVM key must not verify the Tezos threshold signature.
    let spsig = Secp256k1Signature::try_from_bytes(&raw64).unwrap();
    let watermarked = watermark_operation(unsigned, GENERIC_WATERMARK);
    assert!(!evm_sppk.verify_signature(&spsig, &watermarked).unwrap());
  }

  // Recovery: serialize only long-lived user key packages (no nonces/presignatures), restore, and sign again.
  let backup = serde_json::to_vec(&shares).unwrap();
  let restored: Vec<KeyShare<Secp256k1>> = serde_json::from_slice(&backup).unwrap();
  let started = Instant::now();
  let restored_sig = threshold_sign_tezos(&restored, &transfer);
  eprintln!(
    "phase=tz2_restored_sign op=transfer elapsed_ms={}",
    started.elapsed().as_millis()
  );
  let restored_raw64 = signature_to_64_bytes(&restored_sig);
  assert_valid_tz2_signature(&tz2_sppk, &tz2_verifying_key, &transfer, &restored_raw64);

  // Compromise-response: backup restoration does not invalidate a retained original quorum.
  let original_secret = reconstruct_secret_key(&shares).unwrap();
  let restored_secret = reconstruct_secret_key(&restored).unwrap();
  assert_eq!(
    Point::generator() * original_secret,
    Point::generator() * restored_secret
  );
}
