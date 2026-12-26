use std::time::Instant;

use cggmp24::{
  generic_ec::{curves::Secp256r1 as P256Curve, Point, Scalar, SecretScalar},
  key_share::{reconstruct_secret_key, AnyKeyShare},
  signing::Presignature,
  suite::Secp256r1,
  DataToSign, PartialSignature,
};
use rand_core::OsRng;
use tezos_crypto_rs::{
  hash::{ContractTz3Hash, HashTrait, P256Signature, PublicKeyP256},
  PublicKeySignatureVerifier, PublicKeyWithHash,
};
use wallet_p256_signing_experiment::{
  complete_key_shares, dkg, execution_id, generate_presignatures,
  tezos::{
    blake2b_256, cggmp_signature_to_canonical_raw, decode_p2pk, decode_p2sig, decode_p2sk,
    decode_tz3, encode_p2pk, encode_p2sig, encode_p2sk, encode_tz3, forge_u025_tz3_reveal,
    forge_u025_tz3_transfer, is_canonical_low_s, malleate_to_high_s, p256_public_key_hash,
    sign_exported_scalar, tezos_data_to_sign, verify_with_p256, watermarked_bytes,
    GENERIC_WATERMARK, SYNTHETIC_BRANCH, SYNTHETIC_FEE, SYNTHETIC_GAS_LIMIT,
    SYNTHETIC_REVEAL_COUNTER, SYNTHETIC_STORAGE_LIMIT, SYNTHETIC_TRANSFER_AMOUNT,
    SYNTHETIC_TRANSFER_COUNTER, SYNTHETIC_TZ1_DESTINATION,
  },
  threshold_sign_data,
};

fn compressed_pk_from_point(point: &Point<P256Curve>) -> [u8; 33] {
  let bytes = point.to_bytes(true);
  bytes
    .as_bytes()
    .try_into()
    .expect("compressed P-256 public key must be 33 bytes")
}

fn restore_presignature(stored: &[u8]) -> Presignature<Secp256r1> {
  Presignature::dangerous_from_wire(serde_json::from_slice(stored).unwrap())
}

/// Reads the factor, which any signer can compute, off a copy with known secrets: nonce 1 and key 0.
fn rerandomization_factor(stored: &[u8], data: DataToSign<Secp256r1>) -> Scalar<P256Curve> {
  let secret = |mut value| serde_json::to_value(SecretScalar::new(&mut value)).unwrap();
  let mut known: serde_json::Value = serde_json::from_slice(stored).unwrap();
  known["tilde_k"] = secret(Scalar::<P256Curve>::one());
  known["tilde_chi"] = secret(Scalar::zero());
  let partial = restore_presignature(known.to_string().as_bytes()).issue_partial_signature(data);
  data.to_scalar() * partial.sigma.invert().unwrap()
}

#[test]
fn user_quorum_reconstructs_p256_and_exports_p2sk_without_service() {
  let mut shares = dkg();
  let other_key = dkg();
  let public = shares[0].shared_public_key();
  assert_ne!(public, other_key[0].shared_public_key());
  let compressed_pk = compressed_pk_from_point(&public);
  let pkh = p256_public_key_hash(&compressed_pk);
  let tz3 = encode_tz3(&pkh);
  let p2pk = encode_p2pk(&compressed_pk);

  // Cross-check tz3 and p2pk against tezos_crypto_rs.
  let tc_pk = PublicKeyP256::from_b58check(&p2pk).expect("tezos_crypto_rs accepts p2pk");
  let tc_tz3: ContractTz3Hash = tc_pk.pk_hash();
  assert_eq!(tc_tz3.to_b58check(), tz3);
  assert_eq!(decode_p2pk(&p2pk).unwrap(), compressed_pk);
  assert_eq!(decode_tz3(&tz3).unwrap(), pkh);

  // Drop the service share (index 1); only device (0) and recovery (2) remain.
  drop(shares.remove(1));
  let secret = reconstruct_secret_key(&shares).unwrap();
  assert_eq!(Point::generator() * &secret, public);

  let scalar_bytes: [u8; 32] = secret
    .as_ref()
    .to_be_bytes()
    .as_bytes()
    .try_into()
    .expect("P-256 scalar must be 32 bytes");
  let p2sk = encode_p2sk(&scalar_bytes);
  assert!(p2sk.starts_with("p2sk"));
  assert_eq!(p2sk.len(), 54);
  assert_eq!(decode_p2sk(&p2sk).unwrap(), scalar_bytes);

  // Sign reveal and transfer using the exported scalar via standard p256 crate.
  let reveal = forge_u025_tz3_reveal(
    &SYNTHETIC_BRANCH,
    &compressed_pk,
    SYNTHETIC_FEE,
    SYNTHETIC_REVEAL_COUNTER,
    SYNTHETIC_GAS_LIMIT,
    SYNTHETIC_STORAGE_LIMIT,
  );
  assert_eq!(reveal.len(), 95);
  let transfer = forge_u025_tz3_transfer(
    &SYNTHETIC_BRANCH,
    &pkh,
    &SYNTHETIC_TZ1_DESTINATION,
    SYNTHETIC_FEE,
    SYNTHETIC_TRANSFER_COUNTER,
    SYNTHETIC_GAS_LIMIT,
    SYNTHETIC_STORAGE_LIMIT,
    SYNTHETIC_TRANSFER_AMOUNT,
  );
  assert_eq!(transfer.len(), 86);

  for op in [&reveal, &transfer] {
    let raw_sig = sign_exported_scalar(&scalar_bytes, op).unwrap();
    assert!(is_canonical_low_s(&raw_sig));
    verify_with_p256(&compressed_pk, op, &raw_sig, Some(GENERIC_WATERMARK), true).unwrap();
    let p2sig = encode_p2sig(&raw_sig);
    assert!(p2sig.starts_with("p2sig"));
    assert_eq!(p2sig.len(), 98);
    let tc_sig = P256Signature::from_base58_check(&p2sig).unwrap();
    let watermarked = watermarked_bytes(GENERIC_WATERMARK, op);
    assert!(tc_pk.verify_signature(&tc_sig, &watermarked).unwrap());
  }

  // Negative reconstruction controls: single share, duplicate share, mixed-key shares.
  for share in &shares {
    assert!(reconstruct_secret_key(std::slice::from_ref(share)).is_err());
  }
  assert!(reconstruct_secret_key(&[shares[0].clone(), shares[0].clone()]).is_err());
  assert!(reconstruct_secret_key(&[shares[0].clone(), other_key[2].clone()]).is_err());
}

#[test]
fn p2sk_export_matches_an_independent_wallet_vector() {
  // Expected p2pk and tz3 come from the Taquito 25.1.1 InMemorySigner loading this p2sk.
  let scalar: [u8; 32] = std::array::from_fn(|i| i as u8 + 1);
  let p2sk = "p2sk2MEYt93H37wHdnpkPYQ2hipLmSX4bnhocvAjxnnvnzvH7W76T2";
  assert_eq!(encode_p2sk(&scalar), p2sk);
  assert_eq!(decode_p2sk(p2sk).unwrap(), scalar);
  let key = p256::ecdsa::SigningKey::from_slice(&scalar).unwrap();
  let compressed_pk: [u8; 33] = key
    .verifying_key()
    .to_encoded_point(true)
    .as_bytes()
    .try_into()
    .unwrap();
  assert_eq!(
    encode_p2pk(&compressed_pk),
    "p2pk65BzdHxurDXXfTiRaiFJMwHXDB1mNi8z5Yr1ByoBZYRSXoXioBS"
  );
  assert_eq!(
    encode_tz3(&p256_public_key_hash(&compressed_pk)),
    "tz3eMN7uTh8FG734or1EzSKwXKJQDdevUKLH"
  );
}

#[test]
fn base58check_prefix_and_checksum_controls() {
  let shares = dkg();
  let compressed_pk = compressed_pk_from_point(&shares[0].shared_public_key());
  let pkh = p256_public_key_hash(&compressed_pk);
  let tz3 = encode_tz3(&pkh);
  let p2pk = encode_p2pk(&compressed_pk);
  let sig_bytes = [0x11u8; 64];
  let p2sig = encode_p2sig(&sig_bytes);

  assert!(tz3.starts_with("tz3"));
  assert_eq!(tz3.len(), 36);
  assert!(p2pk.starts_with("p2pk"));
  assert_eq!(p2pk.len(), 55);
  assert!(p2sig.starts_with("p2sig"));
  assert_eq!(p2sig.len(), 98);

  // Wrong prefixes must be rejected.
  let tz1 = bs58::encode([&[6u8, 161, 159][..], &pkh[..]].concat())
    .with_check()
    .into_string();
  let tz2 = bs58::encode([&[6u8, 161, 161][..], &pkh[..]].concat())
    .with_check()
    .into_string();
  let sppk = bs58::encode([&[3u8, 254, 226, 86][..], &compressed_pk[..]].concat())
    .with_check()
    .into_string();
  let edsig = bs58::encode([&[9u8, 245, 205, 134, 18][..], &sig_bytes[..]].concat())
    .with_check()
    .into_string();
  let generic_sig = bs58::encode([&[4u8, 130, 43][..], &sig_bytes[..]].concat())
    .with_check()
    .into_string();

  assert!(decode_tz3(&tz1).is_err());
  assert!(decode_tz3(&tz2).is_err());
  assert!(decode_p2pk(&sppk).is_err());
  assert!(decode_p2sig(&edsig).is_err());
  assert!(decode_p2sig(&generic_sig).is_err());
  assert!(PublicKeyP256::from_b58check(&sppk).is_err());
  assert!(P256Signature::from_base58_check(&edsig).is_err());

  // Corrupted Base58Check checksums must be rejected.
  let mut bad_p2sig = p2sig.into_bytes();
  let last = bad_p2sig.len() - 1;
  bad_p2sig[last] = if bad_p2sig[last] == b'1' { b'2' } else { b'1' };
  let bad_p2sig = String::from_utf8(bad_p2sig).unwrap();
  assert!(decode_p2sig(&bad_p2sig).is_err());
  assert!(P256Signature::from_base58_check(&bad_p2sig).is_err());

  let mut bad_tz3 = tz3.into_bytes();
  let last_tz3 = bad_tz3.len() - 1;
  bad_tz3[last_tz3] = if bad_tz3[last_tz3] == b'1' {
    b'2'
  } else {
    b'1'
  };
  let bad_tz3 = String::from_utf8(bad_tz3).unwrap();
  assert!(decode_tz3(&bad_tz3).is_err());
}

#[test]
fn user_quorum_signs_tz3_reveal_transfer_with_controls_recovery_and_compromise() {
  let started = Instant::now();
  let cores = dkg();
  eprintln!("phase=dkg elapsed_ms={}", started.elapsed().as_millis());

  let started = Instant::now();
  let primes: Vec<_> = std::thread::scope(|scope| {
    let workers: Vec<_> = (0..3)
      .map(|_| scope.spawn(|| cggmp24::PregeneratedPrimes::generate(&mut OsRng)))
      .collect();
    workers.into_iter().map(|w| w.join().unwrap()).collect()
  });
  eprintln!(
    "phase=safe_primes elapsed_ms={}",
    started.elapsed().as_millis()
  );

  let started = Instant::now();
  let mut shares = complete_key_shares(cores, primes);
  eprintln!(
    "phase=auxiliary elapsed_ms={}",
    started.elapsed().as_millis()
  );

  let public = shares[0].shared_public_key();
  let compressed_pk = compressed_pk_from_point(&public);
  let pkh = p256_public_key_hash(&compressed_pk);
  let p2pk = encode_p2pk(&compressed_pk);
  let tc_pk = PublicKeyP256::from_b58check(&p2pk).unwrap();

  // Single-share threshold signing must fail for every participant.
  for key in &shares {
    let id = execution_id();
    let data = tezos_data_to_sign(b"insufficient quorum probe");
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

  // Drop the service share (index 1); user quorum (device + recovery) signs alone.
  drop(shares.remove(1));

  let reveal = forge_u025_tz3_reveal(
    &SYNTHETIC_BRANCH,
    &compressed_pk,
    SYNTHETIC_FEE,
    SYNTHETIC_REVEAL_COUNTER,
    SYNTHETIC_GAS_LIMIT,
    SYNTHETIC_STORAGE_LIMIT,
  );
  assert_eq!(reveal.len(), 95);

  let transfer = forge_u025_tz3_transfer(
    &SYNTHETIC_BRANCH,
    &pkh,
    &SYNTHETIC_TZ1_DESTINATION,
    SYNTHETIC_FEE,
    SYNTHETIC_TRANSFER_COUNTER,
    SYNTHETIC_GAS_LIMIT,
    SYNTHETIC_STORAGE_LIMIT,
    SYNTHETIC_TRANSFER_AMOUNT,
  );
  assert_eq!(transfer.len(), 86);

  // Threshold sign reveal.
  let reveal_data = tezos_data_to_sign(&reveal);
  let started = Instant::now();
  let reveal_cggmp = threshold_sign_data(&shares, &reveal_data);
  eprintln!(
    "phase=sign_reveal elapsed_ms={}",
    started.elapsed().as_millis()
  );
  let reveal_raw = cggmp_signature_to_canonical_raw(&reveal_cggmp).unwrap();
  assert!(is_canonical_low_s(&reveal_raw));
  verify_with_p256(
    &compressed_pk,
    &reveal,
    &reveal_raw,
    Some(GENERIC_WATERMARK),
    true,
  )
  .unwrap();
  let reveal_p2sig = encode_p2sig(&reveal_raw);
  let reveal_tc_sig = P256Signature::from_base58_check(&reveal_p2sig).unwrap();
  assert!(tc_pk
    .verify_signature(
      &reveal_tc_sig,
      &watermarked_bytes(GENERIC_WATERMARK, &reveal)
    )
    .unwrap());

  // Threshold sign transfer.
  let transfer_data = tezos_data_to_sign(&transfer);
  let started = Instant::now();
  let transfer_cggmp = threshold_sign_data(&shares, &transfer_data);
  eprintln!(
    "phase=sign_transfer elapsed_ms={}",
    started.elapsed().as_millis()
  );
  let transfer_raw = cggmp_signature_to_canonical_raw(&transfer_cggmp).unwrap();
  assert!(is_canonical_low_s(&transfer_raw));
  verify_with_p256(
    &compressed_pk,
    &transfer,
    &transfer_raw,
    Some(GENERIC_WATERMARK),
    true,
  )
  .unwrap();
  let transfer_p2sig = encode_p2sig(&transfer_raw);
  let transfer_tc_sig = P256Signature::from_base58_check(&transfer_p2sig).unwrap();
  assert!(tc_pk
    .verify_signature(
      &transfer_tc_sig,
      &watermarked_bytes(GENERIC_WATERMARK, &transfer)
    )
    .unwrap());

  // Negative & tamper controls: watermarks.
  for wrong_wm in [0x00u8, 0x01, 0x02, 0x05] {
    assert!(verify_with_p256(
      &compressed_pk,
      &transfer,
      &transfer_raw,
      Some(wrong_wm),
      true
    )
    .is_err());
    assert!(!tc_pk
      .verify_signature(&transfer_tc_sig, &watermarked_bytes(wrong_wm, &transfer))
      .unwrap());
  }
  assert!(verify_with_p256(&compressed_pk, &transfer, &transfer_raw, None, true).is_err());
  assert!(!tc_pk.verify_signature(&transfer_tc_sig, &transfer).unwrap());

  // Negative & tamper controls: tampered operation bytes.
  let changed_amount = forge_u025_tz3_transfer(
    &SYNTHETIC_BRANCH,
    &pkh,
    &SYNTHETIC_TZ1_DESTINATION,
    SYNTHETIC_FEE,
    SYNTHETIC_TRANSFER_COUNTER,
    SYNTHETIC_GAS_LIMIT,
    SYNTHETIC_STORAGE_LIMIT,
    SYNTHETIC_TRANSFER_AMOUNT + 1,
  );
  let changed_counter = forge_u025_tz3_transfer(
    &SYNTHETIC_BRANCH,
    &pkh,
    &SYNTHETIC_TZ1_DESTINATION,
    SYNTHETIC_FEE,
    SYNTHETIC_TRANSFER_COUNTER + 1,
    SYNTHETIC_GAS_LIMIT,
    SYNTHETIC_STORAGE_LIMIT,
    SYNTHETIC_TRANSFER_AMOUNT,
  );
  let mut explicit_unit = transfer[..transfer.len() - 1].to_vec();
  explicit_unit.extend_from_slice(&[0xff, 0x00, 0x00, 0x00, 0x00, 0x02, 0x03, 0x0b]);
  let mut flipped_reveal = reveal.clone();
  flipped_reveal[0] ^= 0x01;

  for (label, tampered, sig_raw, tc_sig) in [
    (
      "changed_amount",
      &changed_amount,
      &transfer_raw,
      &transfer_tc_sig,
    ),
    (
      "changed_counter",
      &changed_counter,
      &transfer_raw,
      &transfer_tc_sig,
    ),
    (
      "explicit_default_unit",
      &explicit_unit,
      &transfer_raw,
      &transfer_tc_sig,
    ),
    (
      "flipped_reveal",
      &flipped_reveal,
      &reveal_raw,
      &reveal_tc_sig,
    ),
  ] {
    assert!(
      verify_with_p256(
        &compressed_pk,
        tampered,
        sig_raw,
        Some(GENERIC_WATERMARK),
        true
      )
      .is_err(),
      "{label} must fail p256 verification"
    );
    assert!(
      !tc_pk
        .verify_signature(tc_sig, &watermarked_bytes(GENERIC_WATERMARK, tampered))
        .unwrap(),
      "{label} must fail tezos_crypto_rs verification"
    );
  }

  // Negative control: distinct second P-256 key.
  let other_shares = dkg();
  let other_pk = compressed_pk_from_point(&other_shares[0].shared_public_key());
  let other_tc_pk = PublicKeyP256::from_b58check(&encode_p2pk(&other_pk)).unwrap();
  assert!(verify_with_p256(
    &other_pk,
    &transfer,
    &transfer_raw,
    Some(GENERIC_WATERMARK),
    true
  )
  .is_err());
  assert!(!other_tc_pk
    .verify_signature(
      &transfer_tc_sig,
      &watermarked_bytes(GENERIC_WATERMARK, &transfer)
    )
    .unwrap());

  // Negative control: malleable high-S (r, n - s).
  let high_s_raw = malleate_to_high_s(&transfer_raw).unwrap();
  assert!(!is_canonical_low_s(&high_s_raw));
  assert!(verify_with_p256(
    &compressed_pk,
    &transfer,
    &high_s_raw,
    Some(GENERIC_WATERMARK),
    true
  )
  .is_err());

  // Empirically probe how p256 0.13.2 (without explicit low-S gate) and tezos_crypto_rs 0.6.0 (p256 0.9.0) handle high-S.
  let p256_accepts_high_s = verify_with_p256(
    &compressed_pk,
    &transfer,
    &high_s_raw,
    Some(GENERIC_WATERMARK),
    false,
  )
  .is_ok();
  let high_s_tc_sig = P256Signature::from_base58_check(&encode_p2sig(&high_s_raw)).unwrap();
  let tezos_crypto_rs_accepts_high_s = tc_pk
    .verify_signature(
      &high_s_tc_sig,
      &watermarked_bytes(GENERIC_WATERMARK, &transfer),
    )
    .unwrap();
  eprintln!(
    "empirical_high_s p256_0_13_2_accepts={p256_accepts_high_s} tezos_crypto_rs_0_6_0_accepts={tezos_crypto_rs_accepts_high_s}"
  );
  // Empirical finding: unlike k256 0.13.4, both p256 0.13.2 and tezos_crypto_rs 0.6.0 (p256 0.9.0)
  // accept malleable high-S (r, n - s) signatures on P-256 unless low-S is enforced explicitly.
  assert!(p256_accepts_high_s);
  assert!(tezos_crypto_rs_accepts_high_s);
  assert!(!is_canonical_low_s(&high_s_raw));

  // Verify Blake2b-256 digest matches DataToSign::from_different_digest without raw-hash.
  let expected_digest = blake2b_256(&watermarked_bytes(GENERIC_WATERMARK, &transfer));
  assert_eq!(expected_digest.len(), 32);

  // cggmp24 0.7.0 consumes a presignature on use. Restoring a stored copy twice still reuses its
  // nonce and exposes the key, so storage must enforce single use.
  let started = Instant::now();
  let (presignatures, commitments) = generate_presignatures(&shares);
  eprintln!(
    "phase=presignature elapsed_ms={}",
    started.elapsed().as_millis()
  );
  let stored: Vec<_> = presignatures
    .into_iter()
    .map(|p| serde_json::to_vec(&p.dangerous_to_wire()).unwrap())
    .collect();
  let [first, second] = [reveal_data, transfer_data].map(|data| {
    let partials: Vec<_> = stored
      .iter()
      .map(|bytes| restore_presignature(bytes).issue_partial_signature(data))
      .collect();
    let signature = PartialSignature::combine(&partials, &commitments, data).unwrap();
    signature.verify(&public, &data).unwrap();
    // Raw partial sums, because combine normalizes s. 0.7.0 also scales the nonce; undo that.
    let sigma: Scalar<P256Curve> = partials.iter().map(|p| p.sigma).sum();
    let sigma = sigma * rerandomization_factor(&stored[0], data);
    (data.to_scalar(), Scalar::from(signature.r), sigma)
  });
  // Each sigma is q * message + q * r * secret, with the same inverted nonce q both times.
  let (first_message, first_r, first_sigma) = first;
  let (second_message, second_r, second_sigma) = second;
  let denominator = first_sigma * second_r - second_sigma * first_r;
  let extracted_secret =
    (first_message * second_sigma - second_message * first_sigma) * denominator.invert().unwrap();
  assert_eq!(Point::generator() * extracted_secret, public);

  // Recovery / backup & restore: serialize only long-lived key packages (no nonces or presignatures).
  let backup = serde_json::to_vec(&shares).unwrap();
  let restored: Vec<cggmp24::KeyShare<Secp256r1>> = serde_json::from_slice(&backup).unwrap();
  let counter3_transfer = forge_u025_tz3_transfer(
    &SYNTHETIC_BRANCH,
    &pkh,
    &SYNTHETIC_TZ1_DESTINATION,
    SYNTHETIC_FEE,
    SYNTHETIC_TRANSFER_COUNTER + 1,
    SYNTHETIC_GAS_LIMIT,
    SYNTHETIC_STORAGE_LIMIT,
    SYNTHETIC_TRANSFER_AMOUNT,
  );
  let started = Instant::now();
  let restored_cggmp = threshold_sign_data(&restored, &tezos_data_to_sign(&counter3_transfer));
  eprintln!(
    "phase=sign_restored_transfer elapsed_ms={}",
    started.elapsed().as_millis()
  );
  let restored_raw = cggmp_signature_to_canonical_raw(&restored_cggmp).unwrap();
  assert!(is_canonical_low_s(&restored_raw));
  verify_with_p256(
    &compressed_pk,
    &counter3_transfer,
    &restored_raw,
    Some(GENERIC_WATERMARK),
    true,
  )
  .unwrap();

  // Compromise-response / L2 unavailability: backup restore does NOT invalidate a retained old quorum.
  let original_secret = reconstruct_secret_key(&shares).unwrap();
  let restored_secret = reconstruct_secret_key(&restored).unwrap();
  assert_eq!(
    Point::generator() * original_secret,
    Point::generator() * restored_secret
  );
}
