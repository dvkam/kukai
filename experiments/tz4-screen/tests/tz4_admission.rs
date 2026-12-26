use blst::min_pk;
use rand::SeedableRng;
use threshold_crypto::SecretKeySet;
use tz4_candidate_screen::{
  aggregate_public_keys, blake2b_256, combine_partial_signatures, compute_rogue_public_key,
  decode_blpk, decode_blsig, decode_blsk_to_be, decode_tz1, decode_tz4, encode_blpk, encode_blsig,
  encode_blsk_from_be, encode_tz4, forge_tz1_to_tz4_transfer, forge_tz4_reveal_with_proof,
  forge_tz4_reveal_without_proof, forge_tz4_transfer, partial_sign, pk_from_sk_be, pkh_from_blpk,
  random_scalar_be, reconstruct_secret_be, sign_operation_full_key, sign_pop_full_key,
  trusted_dealer_split, verify_operation_signature, verify_pop, verify_with_dst,
  watermark_operation, TrustedDealerShare, DEVICE, GENERIC_WATERMARK, POP_DST, RECOVERY, SERVICE,
  SIGN_DST, SYNTHETIC_BRANCH,
};

const SYNTHETIC_TZ1: &str = "tz1YW31pcYhHMacKHZbZUTBVXXTptpDKLUEK";

fn mutate_tail(encoded: &str) -> String {
  let last = encoded.chars().last().unwrap();
  let replacement = if last == '1' { '2' } else { '1' };
  format!("{}{}", &encoded[..encoded.len() - 1], replacement)
}

#[test]
fn octez_vectors_and_tezos_bls_encodings_roundtrip() {
  let mut rng = rand::rngs::StdRng::seed_from_u64(0x7a40_0001);
  let sk_be = random_scalar_be(&mut rng).unwrap();
  let pk = pk_from_sk_be(&sk_be).unwrap();
  let pkh = pkh_from_blpk(&pk);

  let blpk = encode_blpk(&pk);
  let tz4 = encode_tz4(&pkh);
  let blsk = encode_blsk_from_be(&sk_be);
  assert!(blpk.starts_with("BLpk"));
  assert!(tz4.starts_with("tz4"));
  assert!(blsk.starts_with("BLsk"));
  assert_eq!(decode_blpk(&blpk).unwrap(), pk);
  assert_eq!(decode_tz4(&tz4).unwrap(), pkh);
  assert_eq!(decode_blsk_to_be(&blsk).unwrap(), sk_be);

  // Confirm BLsk stores little-endian bytes: reversing again gives a different scalar/public key.
  let mut wrong_order = sk_be;
  wrong_order.reverse();
  if let Ok(wrong_pk) = pk_from_sk_be(&wrong_order) {
    assert_ne!(wrong_pk, pk);
  }

  let proof = sign_pop_full_key(&sk_be, &pk).unwrap();
  let blsig = encode_blsig(&proof);
  assert!(blsig.starts_with("BLsig"));
  assert_eq!(decode_blsig(&blsig).unwrap(), proof);
  assert!(verify_pop(&pk, &proof));

  // Cross-implementation vector verified byte-for-byte against @taquito/signer 25.1.1 InMemorySigner
  // (also checked in tests/check-tezos-tz4-exit.cjs).
  let synthetic_sk_be: [u8; 32] = core::array::from_fn(|i| (i + 1) as u8);
  let synthetic_pk = pk_from_sk_be(&synthetic_sk_be).unwrap();
  let synthetic_pkh = pkh_from_blpk(&synthetic_pk);
  let synthetic_blsk = encode_blsk_from_be(&synthetic_sk_be);
  let synthetic_pop = sign_pop_full_key(&synthetic_sk_be, &synthetic_pk).unwrap();
  let synthetic_sig = sign_operation_full_key(
    &synthetic_sk_be,
    &watermark_operation(&[0x01, 0x02, 0x03, 0x04], GENERIC_WATERMARK),
  )
  .unwrap();
  assert_eq!(
    synthetic_blsk,
    "BLsk1k4LkSzXLfCddjbmZgyE2BxeGqMCxUvxGeH8cCCQSxpSLLjHYb"
  );
  assert_eq!(
    encode_blpk(&synthetic_pk),
    "BLpk1r5QevhPRNQTSQKk8fHkVngGFczt5LecovN3G1YfTvTcZSTGUtBapMtfP349Hekfnw53A8gH"
  );
  assert_eq!(
    encode_tz4(&synthetic_pkh),
    "tz4X5boKrC7izwb476HCo5UJcmLfkSwBYyFP"
  );
  assert_eq!(
    encode_blsig(&synthetic_pop),
    "BLsigAKh19VTWe4MPuMEVezr4KX37LHf5uSULyRPHv9vEghHETT7agBFLmioL61ezNaZwhzSawsdQbieabFX313nHht5LemiVQNiw3J3AH3f8z2TDQm5PabCUiWb63i8NFTGyp5NC3PLD9"
  );
  assert_eq!(
    encode_blsig(&synthetic_sig),
    "BLsigBD5o3sUtgqEbiB7Lrh8zCm9DYGMfjcxLLtU37tXSga3izeUWUPRAN36agRXYWxW263eKEvWDrQv7MrxUVh4jBszj8RL6SGFRG5USdQ3c7hXVGhn6mtuyfzvBEEognhPtaD753jBek"
  );

  // Verify corrupted Base58Check checksums and foreign prefix substitution are rejected.
  assert!(decode_blpk(&mutate_tail(&blpk)).is_err());
  assert!(decode_tz4(&mutate_tail(&tz4)).is_err());
  assert!(decode_blsig(&mutate_tail(&blsig)).is_err());
  assert!(decode_blsk_to_be(&mutate_tail(&blsk)).is_err());
  assert!(decode_tz4(SYNTHETIC_TZ1).is_err());
}

#[test]
fn trusted_dealer_threshold_signing_and_pop_for_tz4_reveal_and_transfer() {
  let mut rng = rand::rngs::StdRng::seed_from_u64(0x7a40_0002);
  let secret_be = random_scalar_be(&mut rng).unwrap();
  let slope_be = random_scalar_be(&mut rng).unwrap();
  let shares = trusted_dealer_split(&secret_be, &slope_be).unwrap();
  assert_eq!(shares.len(), 3);

  let device = &shares[0];
  let service = &shares[1];
  let recovery = &shares[2];
  assert_eq!(
    (device.index, service.index, recovery.index),
    (DEVICE, SERVICE, RECOVERY)
  );

  let group_pk = device.group_pk().unwrap();
  let source_pkh = pkh_from_blpk(&group_pk);
  let dest_tz1_pkh = decode_tz1(SYNTHETIC_TZ1).unwrap();

  // Threshold reveal proof of possession across all three 2-of-3 quorums.
  let expected_pop = sign_pop_full_key(&secret_be, &group_pk).unwrap();
  let quorums = [[device, service], [device, recovery], [service, recovery]];
  for [a, b] in quorums {
    let p_a = partial_sign(a, &group_pk, POP_DST).unwrap();
    let p_b = partial_sign(b, &group_pk, POP_DST).unwrap();
    // Single partial signature must not verify against the group public key.
    assert!(!verify_pop(&group_pk, &p_a.1));
    assert!(!verify_pop(&group_pk, &p_b.1));
    let combined_pop = combine_partial_signatures(&[p_a, p_b]).unwrap();
    assert_eq!(combined_pop, expected_pop);
    assert!(verify_pop(&group_pk, &combined_pop));
  }

  // Forge U025 tz4 reveal with proof (210 bytes) and tz4 -> tz1 transfer (86 bytes).
  let reveal_unsigned =
    forge_tz4_reveal_with_proof(SYNTHETIC_BRANCH, source_pkh, group_pk, expected_pop);
  assert_eq!(reveal_unsigned.len(), 210);
  let transfer_unsigned = forge_tz4_transfer(SYNTHETIC_BRANCH, source_pkh, dest_tz1_pkh);
  assert_eq!(transfer_unsigned.len(), 86);

  // All three 2-of-3 quorums ({device, service}, {device, recovery}, {service, recovery})
  // produce byte-identical BLsig values matching the reconstructed full key for reveal and transfer.
  for unsigned in [&reveal_unsigned, &transfer_unsigned] {
    let watermarked = watermark_operation(unsigned, GENERIC_WATERMARK);
    let expected_sig = sign_operation_full_key(&secret_be, &watermarked).unwrap();
    for [a, b] in quorums {
      let p_a = partial_sign(a, &watermarked, SIGN_DST).unwrap();
      let p_b = partial_sign(b, &watermarked, SIGN_DST).unwrap();
      assert!(!verify_operation_signature(&group_pk, &watermarked, &p_a.1));
      assert!(!verify_operation_signature(&group_pk, &watermarked, &p_b.1));
      let combined = combine_partial_signatures(&[p_a, p_b]).unwrap();
      assert_eq!(combined, expected_sig);
      assert!(verify_operation_signature(
        &group_pk,
        &watermarked,
        &combined
      ));
    }
  }

  // Independent recipient handling: tz1 -> tz4 transfer (86 bytes) requires no owned tz4 key.
  let recipient_transfer = forge_tz1_to_tz4_transfer(SYNTHETIC_BRANCH, dest_tz1_pkh, source_pkh);
  assert_eq!(recipient_transfer.len(), 86);
  assert_eq!(&recipient_transfer[63..65], &[0x00, 0x03]);
}

#[test]
fn rogue_key_attack_succeeds_without_pop_and_is_blocked_by_pop() {
  let mut rng = rand::rngs::StdRng::seed_from_u64(0x7a40_0003);
  let honest_sk = random_scalar_be(&mut rng).unwrap();
  let honest_pk = pk_from_sk_be(&honest_sk).unwrap();
  let honest_pop = sign_pop_full_key(&honest_sk, &honest_pk).unwrap();
  assert!(verify_pop(&honest_pk, &honest_pop));

  // Attacker chooses sk_2 and publishes pk_rogue = [sk_2] G1 - honest_pk.
  let attacker_sk = random_scalar_be(&mut rng).unwrap();
  let rogue_pk = compute_rogue_public_key(&honest_pk, &attacker_sk).unwrap();
  let aggregate_pk = aggregate_public_keys(&[honest_pk, rogue_pk]).unwrap();
  assert_eq!(aggregate_pk, pk_from_sk_be(&attacker_sk).unwrap());

  // Without PoP enforcement, attacker forges a valid aggregate signature using attacker_sk alone.
  let forged_message = watermark_operation(b"unauthorized-aggregate-tx", GENERIC_WATERMARK);
  let forged_sig = sign_operation_full_key(&attacker_sk, &forged_message).unwrap();
  assert!(verify_operation_signature(
    &aggregate_pk,
    &forged_message,
    &forged_sig
  ));

  // With PoP enforcement, attacker cannot produce a valid PoP for rogue_pk.
  let attacker_pop = sign_pop_full_key(&attacker_sk, &rogue_pk).unwrap();
  let sig_domain_over_rogue_pk = sign_operation_full_key(&attacker_sk, &rogue_pk).unwrap();
  assert!(!verify_pop(&rogue_pk, &attacker_pop));
  assert!(!verify_pop(&rogue_pk, &honest_pop));
  assert!(!verify_pop(&rogue_pk, &sig_domain_over_rogue_pk));

  // P3-04 failure rule: a valid BLS operation signature on a tz4 reveal without a valid PoP fails.
  let honest_pkh = pkh_from_blpk(&honest_pk);
  let proofless_reveal = forge_tz4_reveal_without_proof(SYNTHETIC_BRANCH, honest_pkh, honest_pk);
  assert_eq!(proofless_reveal.len(), 110);
  let proofless_watermarked = watermark_operation(&proofless_reveal, GENERIC_WATERMARK);
  let valid_outer_sig = sign_operation_full_key(&honest_sk, &proofless_watermarked).unwrap();
  assert!(verify_operation_signature(
    &honest_pk,
    &proofless_watermarked,
    &valid_outer_sig
  ));
  // Checking the U025 reveal proof presence flag (last byte is 0x00) rejects the proof-less reveal.
  assert_eq!(*proofless_reveal.last().unwrap(), 0x00);

  // Even with a present proof field, a wrong-domain proof (SIGN_DST instead of POP_DST) fails PoP verification.
  let wrong_domain_proof = sign_operation_full_key(&honest_sk, &honest_pk).unwrap();
  assert!(!verify_pop(&honest_pk, &wrong_domain_proof));
  let reveal_bad_proof =
    forge_tz4_reveal_with_proof(SYNTHETIC_BRANCH, honest_pkh, honest_pk, wrong_domain_proof);
  let bad_proof_watermarked = watermark_operation(&reveal_bad_proof, GENERIC_WATERMARK);
  let valid_outer_sig_bad_proof =
    sign_operation_full_key(&honest_sk, &bad_proof_watermarked).unwrap();
  assert!(verify_operation_signature(
    &honest_pk,
    &bad_proof_watermarked,
    &valid_outer_sig_bad_proof
  ));
  let embedded_proof: [u8; 96] = reveal_bad_proof[114..210].try_into().unwrap();
  assert!(!verify_pop(&honest_pk, &embedded_proof));
}

#[test]
fn negative_and_tamper_controls_and_threshold_crypto_incompatibility() {
  let mut rng = rand::rngs::StdRng::seed_from_u64(0x7a40_0004);
  let sk1 = random_scalar_be(&mut rng).unwrap();
  let slope1 = random_scalar_be(&mut rng).unwrap();
  let shares1 = trusted_dealer_split(&sk1, &slope1).unwrap();
  let pk1 = shares1[0].group_pk().unwrap();
  let pkh1 = pkh_from_blpk(&pk1);

  let sk2 = random_scalar_be(&mut rng).unwrap();
  let slope2 = random_scalar_be(&mut rng).unwrap();
  let shares2 = trusted_dealer_split(&sk2, &slope2).unwrap();
  let pk2 = shares2[0].group_pk().unwrap();

  let dest_tz1_pkh = decode_tz1(SYNTHETIC_TZ1).unwrap();
  let pop1 = sign_pop_full_key(&sk1, &pk1).unwrap();
  let reveal = forge_tz4_reveal_with_proof(SYNTHETIC_BRANCH, pkh1, pk1, pop1);
  let transfer = forge_tz4_transfer(SYNTHETIC_BRANCH, pkh1, dest_tz1_pkh);
  let reveal_wm = watermark_operation(&reveal, GENERIC_WATERMARK);
  let transfer_wm = watermark_operation(&transfer, GENERIC_WATERMARK);
  let reveal_sig = sign_operation_full_key(&sk1, &reveal_wm).unwrap();
  let transfer_sig = sign_operation_full_key(&sk1, &transfer_wm).unwrap();

  // Wrong watermarks and missing watermark.
  assert!(!verify_operation_signature(
    &pk1,
    &watermark_operation(&transfer, 0x02),
    &transfer_sig
  ));
  assert!(!verify_operation_signature(
    &pk1,
    &watermark_operation(&transfer, 0x05),
    &transfer_sig
  ));
  assert!(!verify_operation_signature(&pk1, &transfer, &transfer_sig));

  // Blake2b-256 prehash is rejected (Tezos BLS hashes raw [0x03 || unsigned_op] directly).
  let prehashed = blake2b_256(&transfer_wm);
  let prehash_sig = sign_operation_full_key(&sk1, &prehashed).unwrap();
  assert!(!verify_operation_signature(
    &pk1,
    &transfer_wm,
    &prehash_sig
  ));

  // Cross-domain confusion: POP proof rejected under SIGN_DST, operation sig rejected under POP_DST.
  assert!(!verify_with_dst(&pk1, &pk1, SIGN_DST, &pop1));
  assert!(!verify_pop(&pk1, &reveal_sig));

  // Cross-key verification fails.
  assert!(!verify_operation_signature(
    &pk2,
    &transfer_wm,
    &transfer_sig
  ));
  assert!(!verify_pop(&pk2, &pop1));

  // Tampered operation bytes: changed reveal public key, flipped proof byte, changed amount, explicit Unit.
  let mut bad_reveal_pk = reveal.clone();
  bad_reveal_pk[65] ^= 0x01;
  assert!(!verify_operation_signature(
    &pk1,
    &watermark_operation(&bad_reveal_pk, GENERIC_WATERMARK),
    &reveal_sig
  ));

  let mut bad_reveal_proof = reveal.clone();
  bad_reveal_proof[209] ^= 0x01;
  assert!(!verify_operation_signature(
    &pk1,
    &watermark_operation(&bad_reveal_proof, GENERIC_WATERMARK),
    &reveal_sig
  ));

  let mut bad_amount = transfer.clone();
  bad_amount[60] ^= 0x01;
  assert!(!verify_operation_signature(
    &pk1,
    &watermark_operation(&bad_amount, GENERIC_WATERMARK),
    &transfer_sig
  ));

  let mut explicit_unit = transfer[..transfer.len() - 1].to_vec();
  explicit_unit.extend_from_slice(&[0xff, 0x00, 0x00, 0x00, 0x00, 0x02, 0x03, 0x0b]);
  assert!(!verify_operation_signature(
    &pk1,
    &watermark_operation(&explicit_unit, GENERIC_WATERMARK),
    &transfer_sig
  ));

  // Mixed shares from two different keys are refused by reconstruction.
  assert!(reconstruct_secret_be(&[shares1[0].clone(), shares2[2].clone()]).is_err());
  // Duplicate participant index is refused.
  assert!(reconstruct_secret_be(&[shares1[0].clone(), shares1[0].clone()]).is_err());
  // Single share is refused.
  assert!(reconstruct_secret_be(&[shares1[0].clone()]).is_err());

  // Reconfirm P2-05 finding: threshold_crypto 0.4.0 default signatures fail both Octez domains.
  let tc_dealer = SecretKeySet::random(1, &mut rng);
  let tc_pks = tc_dealer.public_keys();
  let tc_pk = tc_pks.public_key();
  let tc_pk_bytes = tc_pk.to_bytes();
  assert!(min_pk::PublicKey::key_validate(&tc_pk_bytes).is_ok());
  for (msg, dst) in [
    (transfer_wm.as_slice(), SIGN_DST),
    (&tc_pk_bytes[..], POP_DST),
  ] {
    let partials = [0_u64, 2].map(|i| (i, tc_dealer.secret_key_share(i).sign(msg)));
    let combined = tc_pks
      .combine_signatures(partials.iter().map(|(i, s)| (*i, s)))
      .unwrap();
    assert!(tc_pk.verify(&combined, msg));
    assert!(!verify_with_dst(
      &tc_pk_bytes,
      msg,
      dst,
      &combined.to_bytes()
    ));
  }
}

#[test]
fn recovery_retained_shares_and_compromise_boundary() {
  let mut rng = rand::rngs::StdRng::seed_from_u64(0x7a40_0005);
  let secret_be = random_scalar_be(&mut rng).unwrap();
  let slope_be = random_scalar_be(&mut rng).unwrap();
  let shares = trusted_dealer_split(&secret_be, &slope_be).unwrap();
  let group_pk = shares[0].group_pk().unwrap();
  let source_pkh = pkh_from_blpk(&group_pk);
  let dest_tz1_pkh = decode_tz1(SYNTHETIC_TZ1).unwrap();

  // Persist only long-lived user shares {device, recovery}; drop service share.
  let device_json = serde_json::to_vec(&shares[0]).unwrap();
  let recovery_json = serde_json::to_vec(&shares[2]).unwrap();
  let restored_device: TrustedDealerShare = serde_json::from_slice(&device_json).unwrap();
  let restored_recovery: TrustedDealerShare = serde_json::from_slice(&recovery_json).unwrap();

  let transfer = forge_tz4_transfer(SYNTHETIC_BRANCH, source_pkh, dest_tz1_pkh);
  let transfer_wm = watermark_operation(&transfer, GENERIC_WATERMARK);
  let p_dev = partial_sign(&restored_device, &transfer_wm, SIGN_DST).unwrap();
  let p_rec = partial_sign(&restored_recovery, &transfer_wm, SIGN_DST).unwrap();
  let restored_sig = combine_partial_signatures(&[p_dev, p_rec]).unwrap();
  assert!(verify_operation_signature(
    &group_pk,
    &transfer_wm,
    &restored_sig
  ));

  // Reconstruct scalar from restored user quorum and verify BLsk roundtrip.
  let reconstructed = reconstruct_secret_be(&[restored_device, restored_recovery]).unwrap();
  assert_eq!(reconstructed, secret_be);
  let blsk = encode_blsk_from_be(&reconstructed);
  assert_eq!(decode_blsk_to_be(&blsk).unwrap(), secret_be);

  // Compromise boundary: restoring a backup does NOT invalidate retained/stolen shares.
  let retained_quorum = reconstruct_secret_be(&[shares[0].clone(), shares[1].clone()]).unwrap();
  assert_eq!(retained_quorum, reconstructed);
}
