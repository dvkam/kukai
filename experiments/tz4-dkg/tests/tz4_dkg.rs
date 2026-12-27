use commonware_cryptography::bls12381::dkg::feldman_desmedt::{
    Dealer, DealerMessageError, DealerPrivMsg, Info, Player, Reveal,
};
use commonware_cryptography::bls12381::primitives::group::{G2_MESSAGE, G2_PROOF_OF_POSSESSION};
use commonware_cryptography::bls12381::primitives::sharing::Mode;
use commonware_cryptography::bls12381::primitives::variant::MinPk;
use commonware_cryptography::ed25519::{PrivateKey, PublicKey};
use commonware_cryptography::Signer;
use commonware_utils::ordered::Set;
use rand::SeedableRng;
use rand_chacha::ChaCha20Rng;
use tz4_dkg_screen::{
    blake2b_256, check_tz4_reveal, encode_blpk, encode_blsig, encode_tz4,
    forge_tz4_reveal_with_proof, forge_tz4_reveal_without_proof, forge_tz4_transfer,
    partial_sign_operation, partial_sign_pop, pkh_from_blpk, recover_signature,
    run_feldman_desmedt_dkg, run_feldman_desmedt_reshare, verify_operation_signature, verify_pop,
    verify_with_dst, watermark_operation, N2f1, DKG_NAMESPACE, GENERIC_WATERMARK, TEZOS_POP_DST,
    TEZOS_SIGN_DST,
};

fn committee_keys(seeds: [u64; 3]) -> Vec<PrivateKey> {
    seeds.into_iter().map(PrivateKey::from_seed).collect()
}

#[test]
fn commonware_dsts_match_tezos_u025_constants() {
    assert_eq!(G2_PROOF_OF_POSSESSION, TEZOS_POP_DST);
    assert_eq!(G2_MESSAGE, TEZOS_SIGN_DST);
}

#[test]
fn dealerless_2_of_3_dkg_produces_valid_tz4_reveal_proof_and_operation_signature() {
    let mut rng = ChaCha20Rng::seed_from_u64(0x7a34_0001);
    let participants = committee_keys([1, 2, 3]);
    let device_pk = participants[0].public_key();
    let service_pk = participants[1].public_key();
    let recovery_pk = participants[2].public_key();

    let dkg = run_feldman_desmedt_dkg(&mut rng, 1, &participants).expect("2-of-3 DKG must succeed");
    assert_eq!(dkg.output.quorum::<N2f1>(), 2);
    assert_eq!(dkg.shares.len(), 3);

    let pkh = pkh_from_blpk(&dkg.group_pk);
    let tz4_address = encode_tz4(&pkh);
    let blpk = encode_blpk(&dkg.group_pk);
    assert!(tz4_address.starts_with("tz4"));
    assert!(blpk.starts_with("BLpk"));

    let quorums = [
        (&device_pk, &service_pk),
        (&device_pk, &recovery_pk),
        (&service_pk, &recovery_pk),
    ];

    // 1. Threshold Tezos tz4 reveal Proof of Possession across all three 2-of-3 quorums.
    let mut pops = Vec::new();
    for (a_pk, b_pk) in quorums {
        let p_a = partial_sign_pop(&dkg.shares[a_pk], &dkg.group_pk);
        let p_b = partial_sign_pop(&dkg.shares[b_pk], &dkg.group_pk);
        let pop =
            recover_signature(dkg.output.public(), [&p_a, &p_b]).expect("recover threshold PoP");
        assert!(
            verify_pop(&dkg.group_pk, &pop),
            "blst 0.3.17 must verify dealerless threshold PoP"
        );
        assert!(encode_blsig(&pop).starts_with("BLsig"));
        pops.push(pop);
    }
    assert_eq!(pops[0], pops[1]);
    assert_eq!(pops[1], pops[2]);

    // 2. Embed the dealerless threshold PoP in a synthetic U025 tz4 reveal operation.
    let branch = [0x11u8; 32];
    let reveal_with_proof = forge_tz4_reveal_with_proof(branch, pkh, dkg.group_pk, pops[0]);
    assert_eq!(reveal_with_proof.len(), 210);
    assert!(check_tz4_reveal(&reveal_with_proof).is_ok());

    let reveal_without_proof = forge_tz4_reveal_without_proof(branch, pkh, dkg.group_pk);
    assert_eq!(reveal_without_proof.len(), 110);
    assert!(check_tz4_reveal(&reveal_without_proof).is_err());

    // 3. Threshold-sign the reveal operation with watermark 0x03 across all three quorums.
    let watermarked_reveal = watermark_operation(&reveal_with_proof, GENERIC_WATERMARK);
    let mut op_sigs = Vec::new();
    for (a_pk, b_pk) in quorums {
        let p_a = partial_sign_operation(&dkg.shares[a_pk], &watermarked_reveal);
        let p_b = partial_sign_operation(&dkg.shares[b_pk], &watermarked_reveal);
        let sig = recover_signature(dkg.output.public(), [&p_a, &p_b])
            .expect("recover reveal op signature");
        assert!(
            verify_operation_signature(&dkg.group_pk, &watermarked_reveal, &sig),
            "blst 0.3.17 must verify dealerless reveal operation signature"
        );
        op_sigs.push(sig);
    }
    assert_eq!(op_sigs[0], op_sigs[1]);
    assert_eq!(op_sigs[1], op_sigs[2]);
}

#[test]
fn dealerless_unilateral_exit_signs_transfer_without_service() {
    let mut rng = ChaCha20Rng::seed_from_u64(0x7a34_0002);
    let participants = committee_keys([11, 12, 13]);
    let device_pk = participants[0].public_key();
    let service_pk = participants[1].public_key();
    let recovery_pk = participants[2].public_key();

    let dkg = run_feldman_desmedt_dkg(&mut rng, 1, &participants).expect("DKG must succeed");
    let source_pkh = pkh_from_blpk(&dkg.group_pk);
    let destination_tz1_pkh = [0x22u8; 20];
    let unsigned_transfer = forge_tz4_transfer([0x33u8; 32], source_pkh, destination_tz1_pkh);
    let watermarked = watermark_operation(&unsigned_transfer, GENERIC_WATERMARK);

    // Unilateral exit: only {device, recovery} sign (service is offline/absent).
    let p_device = partial_sign_operation(&dkg.shares[&device_pk], &watermarked);
    let p_recovery = partial_sign_operation(&dkg.shares[&recovery_pk], &watermarked);
    let exit_sig = recover_signature(dkg.output.public(), [&p_device, &p_recovery])
        .expect("unilateral exit recovery");
    assert!(verify_operation_signature(
        &dkg.group_pk,
        &watermarked,
        &exit_sig
    ));

    // Confirm byte-identity with the normal {device, service} quorum.
    let p_service = partial_sign_operation(&dkg.shares[&service_pk], &watermarked);
    let normal_sig = recover_signature(dkg.output.public(), [&p_device, &p_service])
        .expect("normal quorum recovery");
    assert_eq!(exit_sig, normal_sig);
}

#[test]
fn cheating_dealer_invalid_private_share_is_rejected() {
    let mut rng = ChaCha20Rng::seed_from_u64(0x7a34_0003);
    let participants = committee_keys([21, 22, 23]);
    let set = Set::try_from(
        participants
            .iter()
            .map(Signer::public_key)
            .collect::<Vec<_>>(),
    )
    .expect("unique keys");

    let info = Info::<MinPk, PublicKey>::new::<N2f1>(
        DKG_NAMESPACE,
        1,
        None,
        Mode::NonZeroCounter,
        Reveal::V1,
        set.clone(),
        set,
    )
    .expect("Info::new");

    let (_, pub_msg, mut priv_msgs) = Dealer::<MinPk, PrivateKey>::start::<N2f1>(
        &mut rng,
        info.clone(),
        participants[0].clone(),
        None,
    )
    .expect("Dealer::start");

    // Pick a different player's private share (valid scalar, wrong evaluation point for player 1).
    let target_pk = participants[1].public_key();
    let wrong_priv_msg: DealerPrivMsg = priv_msgs
        .drain(..)
        .find(|(pk, _)| pk != &target_pk)
        .expect("other player share")
        .1;

    let mut player =
        Player::<MinPk, PrivateKey>::new(info, participants[1].clone()).expect("Player::new");
    let err = player
        .dealer_message::<N2f1>(participants[0].public_key(), pub_msg, wrong_priv_msg)
        .expect_err("tampered share must fail Feldman commitment verification");
    assert!(matches!(err, DealerMessageError::InvalidDealerShare));
}

#[test]
fn resharing_with_two_surviving_dealers_preserves_tz4_address_and_invalidates_old_share() {
    let mut rng = ChaCha20Rng::seed_from_u64(0x7a34_0004);
    let round1_participants = committee_keys([31, 32, 33]);
    let device_sk = round1_participants[0].clone();
    let old_service_sk = round1_participants[1].clone();
    let recovery_sk = round1_participants[2].clone();

    let round1 = run_feldman_desmedt_dkg(&mut rng, 1, &round1_participants).expect("round 1 DKG");
    let tz4_before = encode_tz4(&pkh_from_blpk(&round1.group_pk));

    // Lose/replace `old_service_sk`; reshare using only the 2 surviving dealers {device, recovery}.
    let new_service_sk = PrivateKey::from_seed(34);
    let surviving_dealers = vec![device_sk.clone(), recovery_sk.clone()];
    let round2_players = vec![
        device_sk.clone(),
        new_service_sk.clone(),
        recovery_sk.clone(),
    ];

    let round2 = run_feldman_desmedt_reshare(
        &mut rng,
        2,
        round1.output.clone(),
        &surviving_dealers,
        &round1.shares,
        &round2_players,
    )
    .expect("round 2 reshare");

    // Same BLpk and tz4 address preserved across rotation.
    assert_eq!(round2.group_pk, round1.group_pk);
    assert_eq!(encode_tz4(&pkh_from_blpk(&round2.group_pk)), tz4_before);

    let msg = watermark_operation(
        &forge_tz4_transfer([0x44u8; 32], pkh_from_blpk(&round1.group_pk), [0x55u8; 20]),
        GENERIC_WATERMARK,
    );

    // Round-1 signature and round-2 signature are byte-identical.
    let r1_sig = recover_signature(
        round1.output.public(),
        [
            &partial_sign_operation(&round1.shares[&device_sk.public_key()], &msg),
            &partial_sign_operation(&round1.shares[&recovery_sk.public_key()], &msg),
        ],
    )
    .expect("round 1 sig");
    let r2_sig = recover_signature(
        round2.output.public(),
        [
            &partial_sign_operation(&round2.shares[&device_sk.public_key()], &msg),
            &partial_sign_operation(&round2.shares[&new_service_sk.public_key()], &msg),
        ],
    )
    .expect("round 2 sig");
    assert_eq!(r1_sig, r2_sig);
    assert!(verify_operation_signature(&round2.group_pk, &msg, &r2_sig));

    // Mixing a round-1 compromised share with a round-2 share at a distinct index must fail blst verification.
    let old_share = &round1.shares[&old_service_sk.public_key()];
    let new_distinct_share = round2
        .shares
        .values()
        .find(|s| s.index != old_share.index)
        .expect("distinct round-2 share index");
    let mixed = recover_signature(
        round2.output.public(),
        [
            &partial_sign_operation(old_share, &msg),
            &partial_sign_operation(new_distinct_share, &msg),
        ],
    )
    .expect("Lagrange interpolation completes algebraically");
    assert!(
        !verify_operation_signature(&round2.group_pk, &msg, &mixed),
        "old compromised share combined with reshared share must not verify"
    );
}

#[test]
fn negative_controls_reject_wrong_dst_watermark_and_prehash() {
    let mut rng = ChaCha20Rng::seed_from_u64(0x7a34_0005);
    let participants = committee_keys([41, 42, 43]);
    let dkg = run_feldman_desmedt_dkg(&mut rng, 1, &participants).expect("DKG");
    let p0 = participants[0].public_key();
    let p1 = participants[1].public_key();

    let unsigned = forge_tz4_transfer([0x66u8; 32], pkh_from_blpk(&dkg.group_pk), [0x77u8; 20]);
    let watermarked = watermark_operation(&unsigned, GENERIC_WATERMARK);
    let sig = recover_signature(
        dkg.output.public(),
        [
            &partial_sign_operation(&dkg.shares[&p0], &watermarked),
            &partial_sign_operation(&dkg.shares[&p1], &watermarked),
        ],
    )
    .expect("recover");

    // Wrong DST (POP_DST instead of SIGN_DST) fails.
    assert!(!verify_with_dst(
        &dkg.group_pk,
        &watermarked,
        TEZOS_POP_DST,
        &sig
    ));
    // Wrong watermark (0x04 instead of 0x03) fails.
    let bad_watermark = watermark_operation(&unsigned, 0x04);
    assert!(!verify_operation_signature(
        &dkg.group_pk,
        &bad_watermark,
        &sig
    ));
    // Prehashed Blake2b-256 payload fails (Tezos tz4 signs raw [0x03 || op]).
    let prehashed = blake2b_256(&watermarked);
    assert!(!verify_operation_signature(&dkg.group_pk, &prehashed, &sig));
}
