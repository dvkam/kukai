use wallet_device_custody_browser_experiment::{
    aggregate_two_signature_shares, dkg_serialized, refresh_serialized, repair_device_share,
    round1_commit_pair, round2_sign_single, sign_single_share_must_fail, sign_two_shares,
    tezos_digest, verify_solana_signature, verify_tezos_signature,
};

#[test]
fn dkg_sign_refresh_and_stale_share_rejection() {
    let gen1 = dkg_serialized().unwrap();
    let sol_msg = b"P3-05 custody test: Solana transfer payload";
    let sig1 = sign_two_shares(
        &gen1.device,
        &gen1.service,
        &gen1.public_key_package,
        sol_msg,
    )
    .unwrap();
    assert!(verify_solana_signature(&gen1.verifying_key, sol_msg, &sig1));
    assert!(!verify_solana_signature(
        &gen1.verifying_key,
        b"mutated",
        &sig1
    ));

    // Tezos watermarked digest verification
    let tz_msg = b"\x03P3-05 custody test: Tezos tz1 transfer payload";
    let tz_sig = sign_two_shares(
        &gen1.device,
        &gen1.service,
        &gen1.public_key_package,
        &tezos_digest(tz_msg),
    )
    .unwrap();
    assert!(verify_tezos_signature(&gen1.verifying_key, tz_msg, &tz_sig));
    assert!(!verify_tezos_signature(
        &gen1.verifying_key,
        &tz_msg[1..],
        &tz_sig
    ));

    // Interrupted refresh fails and leaves gen1 intact
    assert!(refresh_serialized(
        &gen1.device,
        &gen1.service,
        &gen1.recovery,
        &gen1.public_key_package,
        true,
    )
    .is_err());

    // Complete refresh rotates to gen2 while preserving group verifying key
    let gen2 = refresh_serialized(
        &gen1.device,
        &gen1.service,
        &gen1.recovery,
        &gen1.public_key_package,
        false,
    )
    .unwrap();
    assert_eq!(gen1.verifying_key, gen2.verifying_key);

    // Stolen gen1 device share cannot sign with gen2 service
    assert!(sign_two_shares(
        &gen1.device,
        &gen2.service,
        &gen2.public_key_package,
        sol_msg
    )
    .is_err());
    assert!(sign_two_shares(
        &gen1.device,
        &gen2.recovery,
        &gen2.public_key_package,
        sol_msg
    )
    .is_err());

    // Residual: a complete quorum of old shares still signs, so rotation needs erasure
    let old = sign_two_shares(
        &gen1.device,
        &gen1.service,
        &gen1.public_key_package,
        sol_msg,
    )
    .unwrap();
    assert!(verify_solana_signature(&gen2.verifying_key, sol_msg, &old));

    // Gen2 device + gen2 service signs cleanly
    let sig2 = sign_two_shares(
        &gen2.device,
        &gen2.service,
        &gen2.public_key_package,
        sol_msg,
    )
    .unwrap();
    assert!(verify_solana_signature(&gen2.verifying_key, sol_msg, &sig2));
}

#[test]
fn recovery_quorum_repair_and_rotation_invalidates_lost_device() {
    let gen1 = dkg_serialized().unwrap();
    let stolen_gen1_device = gen1.device.clone();

    let repaired =
        repair_device_share(&gen1.service, &gen1.recovery, &gen1.public_key_package).unwrap();
    let gen2 = refresh_serialized(
        &repaired,
        &gen1.service,
        &gen1.recovery,
        &gen1.public_key_package,
        false,
    )
    .unwrap();
    assert_eq!(gen1.verifying_key, gen2.verifying_key);

    let msg = b"P3-05 post-recovery signing payload";
    assert!(sign_two_shares(
        &stolen_gen1_device,
        &gen2.service,
        &gen2.public_key_package,
        msg
    )
    .is_err());
    let sig = sign_two_shares(&gen2.device, &gen2.service, &gen2.public_key_package, msg).unwrap();
    assert!(verify_solana_signature(&gen2.verifying_key, msg, &sig));
}

#[test]
fn single_share_cannot_sign_and_cross_session_replay_fails() {
    let gen1 = dkg_serialized().unwrap();
    let msg = b"P3-05 single-share and replay control";
    assert_eq!(
        sign_single_share_must_fail(&gen1.service, &gen1.public_key_package, msg).unwrap_err(),
        "round2 sign: Incorrect number of commitments."
    );
    // Lowering the threshold in the attacker's own files must not help either. The last
    // byte of both packages is min_signers.
    let lower = |bytes: &[u8]| {
        let mut out = bytes.to_vec();
        assert_eq!(out.pop(), Some(2));
        out.push(1);
        out
    };
    assert_eq!(
        sign_single_share_must_fail(&lower(&gen1.service), &lower(&gen1.public_key_package), msg)
            .unwrap_err(),
        "aggregate: Invalid signature."
    );

    let s1 = round1_commit_pair(&gen1.device, &gen1.service, msg).unwrap();
    let s2 = round1_commit_pair(&gen1.device, &gen1.service, msg).unwrap();
    let nonces = [&s1.nonces_a, &s1.nonces_b, &s2.nonces_a, &s2.nonces_b];
    for (index, nonce) in nonces.iter().enumerate() {
        assert!(!nonces[..index].contains(nonce), "nonce reused");
    }
    let d1 = round2_sign_single(&gen1.device, &s1.nonces_a, &s1.signing_package).unwrap();
    let svc2 = round2_sign_single(&gen1.service, &s2.nonces_b, &s2.signing_package).unwrap();
    // Cross-session signature share replay must fail aggregation
    assert!(aggregate_two_signature_shares(
        s2.id_a,
        &d1,
        s2.id_b,
        &svc2,
        &s2.signing_package,
        &gen1.public_key_package,
    )
    .is_err());
}
