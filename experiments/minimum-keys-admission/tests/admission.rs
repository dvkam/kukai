use std::collections::BTreeMap;
use std::time::Instant;

use alloy_consensus::{transaction::SignerRecoverable, SignableTransaction, TxEnvelope};
use alloy_eips::eip2718::Decodable2718;
use alloy_primitives::{Address, Signature as AlloySignature, TxKind, U256};
use cggmp24::{
  generic_ec::{Point, Scalar},
  hd_wallet::{DeriveShift, NonHardenedIndex, Slip10},
  key_share::{reconstruct_secret_key, AnyKeyShare},
  supported_curves::Secp256k1,
  PartialSignature,
};
use frost_ed25519 as frost;
use wallet_minimum_keys_admission_experiment::{
  ed25519::{
    self, CoordinatorAttackError, DkgAttack, DEVICE as ED_DEVICE, RECOVERY as ED_RECOVERY,
    SERVICE as ED_SERVICE, TEZOS_GENERIC_WATERMARK,
  },
  secp256k1::{self, CggmpKeygenAttack, BASE_CHAIN_ID, ETHEREUM_CHAIN_ID, SERVICE as SECP_SERVICE},
};

/// Turn a valid Ed25519 signature `(R, S)` into the non-canonical twin `(R, S + L)`.
fn add_group_order_to_s(signature: &[u8; 64]) -> [u8; 64] {
  let mut order = [0u8; 32];
  order[..16].copy_from_slice(&0x14def9dea2f79cd65812631a5cf5d3ed_u128.to_le_bytes());
  order[31] = 0x10;
  let mut out = *signature;
  let mut carry = 0u16;
  for (byte, add) in out[32..].iter_mut().zip(order) {
    let sum = u16::from(*byte) + u16::from(add) + carry;
    *byte = sum as u8;
    carry = sum >> 8;
  }
  assert_eq!(carry, 0);
  out
}

#[test]
fn ed25519_derivation_cost_and_chain_family_separation() {
  // Warm up once before timing.
  let _ = ed25519::dkg();
  let samples = 10usize;
  let mut timings_us = Vec::with_capacity(samples);
  let mut key_pkg_bytes = 0usize;
  let mut pub_pkg_bytes = 0usize;

  for _ in 0..samples {
    let started = Instant::now();
    let group = ed25519::dkg();
    timings_us.push(started.elapsed().as_micros());
    let device_id: frost::Identifier = ED_DEVICE.try_into().unwrap();
    key_pkg_bytes = group.shares[&device_id].serialize().unwrap().len();
    pub_pkg_bytes = group.public.serialize().unwrap().len();
  }
  timings_us.sort_unstable();
  let median_us = timings_us[samples / 2];
  let max_us = *timings_us.last().unwrap();

  // Chain-family separation: Solana and Tezos tz1 must use separate DKG keys.
  let solana = ed25519::dkg();
  let tezos = ed25519::dkg();
  assert_ne!(solana.public.verifying_key(), tezos.public.verifying_key());
  let device_id: frost::Identifier = ED_DEVICE.try_into().unwrap();
  let sol_addr = ed25519::solana_address_from_key_package(&solana.shares[&device_id]);
  let (_pkh, tz1_addr) = ed25519::tezos_tz1_from_key_package(&tezos.shares[&device_id]);
  assert!(tz1_addr.starts_with("tz1"));
  assert_ne!(sol_addr, tz1_addr);

  eprintln!(
    "metric=ed25519_dkg samples={samples} median_us={median_us} max_us={max_us} key_package_bytes={key_pkg_bytes} public_key_package_bytes={pub_pkg_bytes}"
  );
}

#[test]
fn solana_representative_transaction_and_negative_controls() {
  // Message bytes built by the Solana SDK (solders 0.29.0) for the same transfer.
  let sdk_message = "01000103111111111111111111111111111111111111111111111111111111111111111122222222222222222222222222222222222222222222222222222222222222220000000000000000000000000000000000000000000000000000000000000000abababababababababababababababababababababababababababababababab01020200010c0200000040420f0000000000";
  let message: String =
    ed25519::solana_transfer_message(&[0x11; 32], &[0x22; 32], &[0xab; 32], 1_000_000)
      .iter()
      .map(|b| format!("{b:02x}"))
      .collect();
  assert_eq!(message, sdk_message);

  let mut solana = ed25519::dkg();
  let tezos = ed25519::dkg();
  let device_id: frost::Identifier = ED_DEVICE.try_into().unwrap();
  let recovery_id: frost::Identifier = ED_RECOVERY.try_into().unwrap();

  // Client-local address derivation from DKG transcript agrees across participants.
  let device_addr = ed25519::solana_address_from_key_package(&solana.shares[&device_id]);
  let recovery_addr = ed25519::solana_address_from_key_package(&solana.shares[&recovery_id]);
  assert_eq!(device_addr, recovery_addr);

  // Drop service share: user quorum (device + recovery) signs.
  drop(
    solana
      .shares
      .remove(&ED_SERVICE.try_into().unwrap())
      .unwrap(),
  );
  let pubkey: [u8; 32] = solana
    .public
    .verifying_key()
    .serialize()
    .unwrap()
    .try_into()
    .unwrap();
  let recipient = [0x22u8; 32];
  let blockhash = [0xab; 32];
  let lamports = 1_000_000u64;
  let tx_msg = ed25519::solana_transfer_message(&pubkey, &recipient, &blockhash, lamports);

  let sig = ed25519::sign(&solana.shares, &solana.public, &tx_msg).unwrap();
  let sig_bytes: [u8; 64] = sig.serialize().unwrap().try_into().unwrap();
  assert!(ed25519::verify_solana_signature(
    &pubkey, &tx_msg, &sig_bytes
  ));

  // Mutated amount rejected.
  let mutated_amount =
    ed25519::solana_transfer_message(&pubkey, &recipient, &blockhash, lamports + 1);
  assert!(!ed25519::verify_solana_signature(
    &pubkey,
    &mutated_amount,
    &sig_bytes
  ));

  // Mutated recipient rejected.
  let mutated_recipient =
    ed25519::solana_transfer_message(&pubkey, &[0x33u8; 32], &blockhash, lamports);
  assert!(!ed25519::verify_solana_signature(
    &pubkey,
    &mutated_recipient,
    &sig_bytes
  ));

  // Replayed transaction with new recent blockhash rejected.
  let replayed_blockhash =
    ed25519::solana_transfer_message(&pubkey, &recipient, &[0xcd; 32], lamports);
  assert!(!ed25519::verify_solana_signature(
    &pubkey,
    &replayed_blockhash,
    &sig_bytes
  ));

  // Malformed signatures: all-zero, flipped R bit, flipped S bit, non-canonical S >= L.
  assert!(!ed25519::verify_solana_signature(
    &pubkey, &tx_msg, &[0u8; 64]
  ));
  let mut flipped_r = sig_bytes;
  flipped_r[0] ^= 0x01;
  assert!(!ed25519::verify_solana_signature(
    &pubkey, &tx_msg, &flipped_r
  ));
  let mut flipped_s = sig_bytes;
  flipped_s[63] ^= 0x01;
  assert!(!ed25519::verify_solana_signature(
    &pubkey, &tx_msg, &flipped_s
  ));
  // S + L satisfies the same curve equation, so only a canonical-range check can reject it.
  let non_canonical_s = add_group_order_to_s(&sig_bytes);
  assert!(!ed25519::verify_solana_signature(
    &pubkey,
    &tx_msg,
    &non_canonical_s
  ));

  // Cross-chain key confusion: Tezos key cannot verify Solana signature.
  let tezos_pk: [u8; 32] = tezos
    .public
    .verifying_key()
    .serialize()
    .unwrap()
    .try_into()
    .unwrap();
  assert!(!ed25519::verify_solana_signature(
    &tezos_pk, &tx_msg, &sig_bytes
  ));
}

#[test]
fn tezos_tz1_representative_transaction_watermarks_and_negative_controls() {
  // Verify unsigned transaction wire encoding matches the Octez U025 synthetic vector
  // committed in experiments/tezos-encoding/synthetic.json (86 bytes).
  let octez_vec = ed25519::tezos_unsigned_transfer(&ed25519::TezosTransferParams {
    branch: [0x42; 32],
    source_tz1_pkh: [0x17; 20],
    destination_tz1_pkh: [0xa5; 20],
    fee_mutez: 500,
    counter: 1,
    gas_limit: 1500,
    storage_limit: 0,
    amount_mutez: 1_000_000,
  });
  let expected_hex = "42424242424242424242424242424242424242424242424242424242424242426c001717171717171717171717171717171717171717f40301dc0b00c0843d0000a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a500";
  let actual_hex: String = octez_vec.iter().map(|b| format!("{b:02x}")).collect();
  assert_eq!(actual_hex, expected_hex);
  assert_eq!(octez_vec.len(), 86);
  // Signing and verifying share this constant, so pin it to the Octez generic-operation value.
  assert_eq!(TEZOS_GENERIC_WATERMARK, 0x03);

  let mut tezos = ed25519::dkg();
  let solana = ed25519::dkg();
  let device_id: frost::Identifier = ED_DEVICE.try_into().unwrap();
  let recovery_id: frost::Identifier = ED_RECOVERY.try_into().unwrap();

  let (source_pkh, device_tz1) = ed25519::tezos_tz1_from_key_package(&tezos.shares[&device_id]);
  let (rec_pkh, recovery_tz1) = ed25519::tezos_tz1_from_key_package(&tezos.shares[&recovery_id]);
  assert_eq!(source_pkh, rec_pkh);
  assert_eq!(device_tz1, recovery_tz1);
  assert!(device_tz1.starts_with("tz1"));

  drop(
    tezos
      .shares
      .remove(&ED_SERVICE.try_into().unwrap())
      .unwrap(),
  );
  let pubkey: [u8; 32] = tezos
    .public
    .verifying_key()
    .serialize()
    .unwrap()
    .try_into()
    .unwrap();

  let base_params = ed25519::TezosTransferParams {
    branch: [0x42u8; 32],
    source_tz1_pkh: source_pkh,
    destination_tz1_pkh: [0xa5u8; 20],
    fee_mutez: 500,
    counter: 1,
    gas_limit: 1500,
    storage_limit: 0,
    amount_mutez: 1_000_000,
  };
  let unsigned_op = ed25519::tezos_unsigned_transfer(&base_params);
  let watermarked = ed25519::tezos_watermarked(TEZOS_GENERIC_WATERMARK, &unsigned_op);
  let digest = ed25519::tezos_digest(&watermarked);
  let sig = ed25519::sign(&tezos.shares, &tezos.public, &digest).unwrap();
  let sig_bytes: [u8; 64] = sig.serialize().unwrap().try_into().unwrap();

  assert!(ed25519::verify_tezos_signature(
    &pubkey,
    &watermarked,
    &sig_bytes
  ));

  // Missing watermark rejected.
  assert!(!ed25519::verify_tezos_signature(
    &pubkey,
    &unsigned_op,
    &sig_bytes
  ));

  // Wrong watermarks (0x01 block, 0x02 endorsement, 0x05 Micheline) rejected.
  for bad_watermark in [0x01u8, 0x02, 0x05] {
    let bad = ed25519::tezos_watermarked(bad_watermark, &unsigned_op);
    assert!(!ed25519::verify_tezos_signature(&pubkey, &bad, &sig_bytes));
  }

  // Replayed / mutated operation fields (branch, counter, amount) rejected.
  let mut branch_params = base_params;
  branch_params.branch = [0x99; 32];
  let replayed_branch = ed25519::tezos_watermarked(
    TEZOS_GENERIC_WATERMARK,
    &ed25519::tezos_unsigned_transfer(&branch_params),
  );
  assert!(!ed25519::verify_tezos_signature(
    &pubkey,
    &replayed_branch,
    &sig_bytes
  ));
  let mut counter_params = base_params;
  counter_params.counter = 2;
  let replayed_counter = ed25519::tezos_watermarked(
    TEZOS_GENERIC_WATERMARK,
    &ed25519::tezos_unsigned_transfer(&counter_params),
  );
  assert!(!ed25519::verify_tezos_signature(
    &pubkey,
    &replayed_counter,
    &sig_bytes
  ));
  let mut amount_params = base_params;
  amount_params.amount_mutez = 1_000_001;
  let mutated_amount = ed25519::tezos_watermarked(
    TEZOS_GENERIC_WATERMARK,
    &ed25519::tezos_unsigned_transfer(&amount_params),
  );
  assert!(!ed25519::verify_tezos_signature(
    &pubkey,
    &mutated_amount,
    &sig_bytes
  ));

  // Malformed signatures rejected.
  assert!(!ed25519::verify_tezos_signature(
    &pubkey,
    &watermarked,
    &[0u8; 64]
  ));
  let mut flipped = sig_bytes;
  flipped[0] ^= 0x01;
  assert!(!ed25519::verify_tezos_signature(
    &pubkey,
    &watermarked,
    &flipped
  ));
  let high_s = add_group_order_to_s(&sig_bytes);
  assert!(!ed25519::verify_tezos_signature(
    &pubkey,
    &watermarked,
    &high_s
  ));

  // Cross-chain key confusion: Solana key cannot verify Tezos signature.
  let solana_pk: [u8; 32] = solana
    .public
    .verifying_key()
    .serialize()
    .unwrap()
    .try_into()
    .unwrap();
  assert!(!ed25519::verify_tezos_signature(
    &solana_pk,
    &watermarked,
    &sig_bytes
  ));
}

#[test]
fn frost_malicious_coordinator_authenticated_broadcast_and_transcript_derivation() {
  // 1. Honest DKG with authenticated echo-broadcast succeeds and all 3 parties derive the same keys.
  let honest = ed25519::dkg_with_coordinator(DkgAttack::None).unwrap();
  let addrs: Vec<String> = honest
    .shares
    .values()
    .map(ed25519::solana_address_from_key_package)
    .collect();
  assert_eq!(addrs[0], addrs[1]);
  assert_eq!(addrs[1], addrs[2]);

  // 2. Equivocating Round 1 broadcast WITH authenticated echo-broadcast aborts deterministically.
  let err = ed25519::dkg_with_coordinator(DkgAttack::EquivocateRound1 {
    enforce_echo_broadcast: true,
  })
  .err()
  .expect("echo broadcast must catch Round 1 equivocation");
  assert_eq!(err, CoordinatorAttackError::BroadcastEquivocationDetected);

  // Reflecting each participant's own echo back to it must not hide the equivocation.
  let reflected = ed25519::dkg_with_coordinator(DkgAttack::EquivocateRound1ReflectingEcho)
    .err()
    .expect("reflected echo must be rejected");
  assert_eq!(reflected, CoordinatorAttackError::SenderMismatch);

  // 3. Without echo-broadcast, Party 2 also sends Party 3 a consistent Round 2 share from its
  // equivocated polynomial: every participant passes Feldman VSS in part3, but Party 1 and Party 3
  // silently derive different group public keys (`TranscriptPublicKeyMismatch`).
  let no_echo_err = ed25519::dkg_with_coordinator(DkgAttack::EquivocateRound1 {
    enforce_echo_broadcast: false,
  })
  .err()
  .expect("equivocated Round 1 + matching Round 2 share must silently split group public keys");
  assert_eq!(
    no_echo_err,
    CoordinatorAttackError::TranscriptPublicKeyMismatch
  );

  // 4. Spoofed sender on Round 1 package is rejected by transport envelope authentication.
  let spoof_err = ed25519::dkg_with_coordinator(DkgAttack::SpoofRound1Sender)
    .err()
    .expect("spoofed Round 1 sender must be rejected");
  assert_eq!(spoof_err, CoordinatorAttackError::InvalidTransportSignature);

  // 5. Tampered Round 2 secret share is rejected by FROST Feldman VSS in part3.
  let tamper_err = ed25519::dkg_with_coordinator(DkgAttack::TamperRound2Share)
    .err()
    .expect("tampered Round 2 share must be rejected");
  assert!(matches!(
    tamper_err,
    CoordinatorAttackError::Frost(frost::Error::InvalidSecretShare { .. })
  ));

  // 6. Malicious coordinator during FROST signing: commitment equivocation between signers.
  let mut user_shares = honest.shares;
  drop(user_shares.remove(&ED_SERVICE.try_into().unwrap()).unwrap());
  let device_id: frost::Identifier = ED_DEVICE.try_into().unwrap();
  let recovery_id: frost::Identifier = ED_RECOVERY.try_into().unwrap();
  let message = b"malicious coordinator commitment equivocation test";
  let (d_nonce, d_commit) = frost::round1::commit(
    user_shares[&device_id].signing_share(),
    &mut rand_core::OsRng,
  );
  let (r_nonce, r_commit) = frost::round1::commit(
    user_shares[&recovery_id].signing_share(),
    &mut rand_core::OsRng,
  );
  let (_fake_nonce, fake_r_commit) = frost::round1::commit(
    user_shares[&recovery_id].signing_share(),
    &mut rand_core::OsRng,
  );

  let pkg_for_device = frost::SigningPackage::new(
    BTreeMap::from([(device_id, d_commit), (recovery_id, fake_r_commit)]),
    message,
  );
  let pkg_for_recovery = frost::SigningPackage::new(
    BTreeMap::from([(device_id, d_commit), (recovery_id, r_commit)]),
    message,
  );
  let d_share = frost::round2::sign(&pkg_for_device, &d_nonce, &user_shares[&device_id]).unwrap();
  let r_share =
    frost::round2::sign(&pkg_for_recovery, &r_nonce, &user_shares[&recovery_id]).unwrap();
  let mixed = BTreeMap::from([(device_id, d_share), (recovery_id, r_share)]);
  assert!(frost::aggregate(&pkg_for_recovery, &mixed, &honest.public).is_err());
  assert!(frost::aggregate(&pkg_for_device, &mixed, &honest.public).is_err());

  // 7. Malicious coordinator message substitution & replay of prior signature share.
  let (orig_pkg, orig_shares) = ed25519::signature_shares(&user_shares, message).unwrap();
  let substituted_pkg =
    frost::SigningPackage::new(orig_pkg.signing_commitments().clone(), b"substituted bytes");
  assert!(frost::aggregate(&substituted_pkg, &orig_shares, &honest.public).is_err());

  let (fresh_pkg, mut fresh_shares) = ed25519::signature_shares(&user_shares, message).unwrap();
  fresh_shares.insert(device_id, orig_shares[&device_id]);
  assert!(frost::aggregate(&fresh_pkg, &fresh_shares, &honest.public).is_err());
}

#[test]
fn cggmp24_malicious_coordinator_reliable_broadcast_and_transcript_derivation() {
  // 1. Honest CGGMP24 core DKG: all 3 participants locally derive the exact same EVM address.
  let honest = secp256k1::dkg(false);
  let addrs: Vec<Address> = honest
    .iter()
    .map(|share| secp256k1::evm_address_from_public_key(&share.shared_public_key()))
    .collect();
  assert_eq!(addrs[0], addrs[1]);
  assert_eq!(addrs[1], addrs[2]);

  // 2. Round 1 broadcast equivocation with enforce_reliable_broadcast(true) (the default)
  // is caught by CGGMP24's built-in echo round: honest parties abort and no party produces a share.
  let equivocation_results = secp256k1::run_keygen_under_malicious_coordinator(
    CggmpKeygenAttack::EquivocateRound1Broadcast {
      enforce_reliable_broadcast: true,
    },
  );
  assert!(
    equivocation_results
      .iter()
      .any(|r| matches!(r, Some(Err(_)))),
    "CGGMP24 reliable broadcast must reject Round 1 equivocation"
  );
  assert!(
    equivocation_results
      .iter()
      .all(|r| !matches!(r, Some(Ok(_)))),
    "no party may complete keygen on Round 1 equivocation"
  );
  // Without the echo round the victim still aborts, but one round later on the decommitment.
  // Compare the reasons, or this control passes with reliable broadcast switched off.
  let reason = |results: &[Option<Result<_, cggmp24::keygen::KeygenError>>]| {
    let errors = results.iter().flatten().filter_map(|r| r.as_ref().err());
    errors.map(|e| format!("{e:?}")).collect::<String>()
  };
  assert!(reason(&equivocation_results).contains("Round1NotReliable"));
  let without_echo = secp256k1::run_keygen_under_malicious_coordinator(
    CggmpKeygenAttack::EquivocateRound1Broadcast {
      enforce_reliable_broadcast: false,
    },
  );
  assert!(reason(&without_echo).contains("InvalidDecommitment"));

  // 3. Tampered Round 2 unicast VSS share is caught by CGGMP24 Feldman VSS verification:
  // the victim aborts and no party produces a share.
  let tamper_results =
    secp256k1::run_keygen_under_malicious_coordinator(CggmpKeygenAttack::TamperRound2UnicastShare);
  assert!(
    tamper_results.iter().any(|r| matches!(r, Some(Err(_)))),
    "CGGMP24 must reject a tampered Round 2 VSS share"
  );
  assert!(
    tamper_results.iter().all(|r| !matches!(r, Some(Ok(_)))),
    "no party may complete keygen on a tampered Round 2 VSS share"
  );
}

#[test]
fn secp256k1_derivation_comparison_evm_chain_binding_and_negative_controls() {
  // The envelope checks read these constants back, so pin them to the published chain IDs.
  assert_eq!((ETHEREUM_CHAIN_ID, BASE_CHAIN_ID), (1, 8453));
  // Warm up once each before timing so measurements are not skewed by cold-start overhead.
  let _ = secp256k1::dkg(false);
  let _ = secp256k1::dkg(true);
  // Measure 5x core DKG with HD disabled vs 5x core DKG with HD enabled.
  let mut no_hd_ms = Vec::new();
  let mut hd_ms = Vec::new();
  let mut core_no_hd_bytes = 0usize;
  let mut core_hd_bytes = 0usize;

  for _ in 0..5 {
    let t0 = Instant::now();
    let cores = secp256k1::dkg(false);
    no_hd_ms.push(t0.elapsed().as_millis());
    core_no_hd_bytes = serde_json::to_vec(&cores[0]).unwrap().len();
  }
  for _ in 0..5 {
    let t0 = Instant::now();
    let cores = secp256k1::dkg(true);
    hd_ms.push(t0.elapsed().as_millis());
    core_hd_bytes = serde_json::to_vec(&cores[0]).unwrap().len();
  }

  // Generate one participant-scoped AuxInfo set (default SecurityLevel128, 1536-bit safe primes).
  let (aux_info, primes_ms, aux_ms) = secp256k1::generate_aux_info();
  let aux_bytes = serde_json::to_vec(&aux_info[0]).unwrap().len();

  // Build three KeyShare sets over the same participant AuxInfo:
  // (1) primary_shares: Release 1 EVM key (hd_wallet = false)
  // (2) secondary_shares: Option B (one core DKG per key, reusing participant AuxInfo)
  // (3) hd_shares: Option C (SLIP-10 non-hardened HD derivation)
  let primary_cores = secp256k1::dkg(false);
  let secondary_cores = secp256k1::dkg(false);
  let hd_cores = secp256k1::dkg(true);

  let mut primary_shares = secp256k1::combine_key_shares(primary_cores, aux_info.clone());
  let mut secondary_shares = secp256k1::combine_key_shares(secondary_cores, aux_info.clone());
  let mut hd_shares = secp256k1::combine_key_shares(hd_cores, aux_info);
  let full_key_share_bytes = serde_json::to_vec(&primary_shares[0]).unwrap().len();

  // Drop service share (index 1) from all three sets: user quorum (device + recovery) only.
  drop(primary_shares.remove(usize::from(SECP_SERVICE)));
  drop(secondary_shares.remove(usize::from(SECP_SERVICE)));
  drop(hd_shares.remove(usize::from(SECP_SERVICE)));

  let primary_pk = primary_shares[0].shared_public_key();
  let primary_account = secp256k1::evm_address_from_public_key(&primary_pk);
  let secondary_pk = secondary_shares[0].shared_public_key();
  let secondary_account = secp256k1::evm_address_from_public_key(&secondary_pk);
  assert_ne!(primary_account, secondary_account);

  // --- Ethereum (chain_id = 1) and Base (chain_id = 8453) representative EIP-1559 verification ---
  let mut primary_sign_ms = Vec::new();
  for chain_id in [ETHEREUM_CHAIN_ID, BASE_CHAIN_ID] {
    let tx = secp256k1::transfer(chain_id, 7);
    let t0 = Instant::now();
    let cggmp_sig = secp256k1::threshold_sign_cggmp(&primary_shares, &tx, None);
    primary_sign_ms.push(t0.elapsed().as_millis());
    let evm_sig = secp256k1::evm_signature_for_account(primary_account, &tx, &cggmp_sig);
    let encoded = secp256k1::verify_eip1559_envelope(&tx, evm_sig, primary_account, &primary_pk);

    // Cross-chain replay (EVM chain binding): Ethereum <-> Base must not recover account.
    let mut other_chain = tx.clone();
    other_chain.chain_id = if chain_id == ETHEREUM_CHAIN_ID {
      BASE_CHAIN_ID
    } else {
      ETHEREUM_CHAIN_ID
    };
    assert_ne!(
      other_chain.into_signed(evm_sig).recover_signer().unwrap(),
      primary_account
    );

    // Nonce replay, value mutation, and recipient mutation must not recover account.
    let mut replayed_nonce = tx.clone();
    replayed_nonce.nonce += 1;
    assert_ne!(
      replayed_nonce
        .into_signed(evm_sig)
        .recover_signer()
        .unwrap(),
      primary_account
    );
    let mut mutated_value = tx.clone();
    mutated_value.value += U256::from(1);
    assert_ne!(
      mutated_value.into_signed(evm_sig).recover_signer().unwrap(),
      primary_account
    );
    let mut mutated_to = tx.clone();
    mutated_to.to = TxKind::Call(Address::from([0x22; 20]));
    assert_ne!(
      mutated_to.into_signed(evm_sig).recover_signer().unwrap(),
      primary_account
    );

    // Flipped signature components (r, s) and flipped envelope signature byte rejected.
    let flipped_r = AlloySignature::new(evm_sig.r() ^ U256::from(1), evm_sig.s(), evm_sig.v());
    assert_ne!(
      tx.clone().into_signed(flipped_r).recover_signer().ok(),
      Some(primary_account)
    );
    let flipped_s = AlloySignature::new(evm_sig.r(), evm_sig.s() ^ U256::from(1), evm_sig.v());
    assert_ne!(
      tx.clone().into_signed(flipped_s).recover_signer().ok(),
      Some(primary_account)
    );
    let mut flipped_env_bytes = encoded.clone();
    let last_idx = flipped_env_bytes.len() - 1;
    flipped_env_bytes[last_idx] ^= 0x01;
    if let Ok(decoded_bad) = TxEnvelope::decode_2718_exact(&flipped_env_bytes) {
      assert_ne!(decoded_bad.recover_signer().ok(), Some(primary_account));
    }

    // Malformed EIP-2718 encodings rejected by Alloy decoder.
    assert!(TxEnvelope::decode_2718_exact(&encoded[..encoded.len() - 1]).is_err());
    let mut trailing = encoded.clone();
    trailing.push(0x00);
    assert!(TxEnvelope::decode_2718_exact(&trailing).is_err());
    let mut bad_type = encoded;
    bad_type[0] = 0x09;
    assert!(TxEnvelope::decode_2718_exact(&bad_type).is_err());
  }

  // --- Option B: second independent core DKG paired with existing AuxInfo ---
  let sec_tx = secp256k1::transfer(ETHEREUM_CHAIN_ID, 1);
  let t_sec = Instant::now();
  let sec_cggmp = secp256k1::threshold_sign_cggmp(&secondary_shares, &sec_tx, None);
  let secondary_sign_ms = t_sec.elapsed().as_millis();
  let sec_evm_sig = secp256k1::evm_signature_for_account(secondary_account, &sec_tx, &sec_cggmp);
  secp256k1::verify_eip1559_envelope(&sec_tx, sec_evm_sig, secondary_account, &secondary_pk);
  assert_ne!(
    sec_tx.into_signed(sec_evm_sig).recover_signer().unwrap(),
    primary_account
  );

  // --- Option C: CGGMP24 SLIP-10 / BIP-32 non-hardened HD derivation ---
  let hd_master_pk = hd_shares[0].shared_public_key();
  let hd_master_account = secp256k1::evm_address_from_public_key(&hd_master_pk);
  let t_derive = Instant::now();
  let child0_pk = secp256k1::derive_hd_public_key(&hd_shares[0], &[0, 0]);
  let child1_pk = secp256k1::derive_hd_public_key(&hd_shares[0], &[0, 1]);
  let derive_two_us = t_derive.elapsed().as_micros();
  let child0_account = secp256k1::evm_address_from_public_key(&child0_pk);
  let child1_account = secp256k1::evm_address_from_public_key(&child1_pk);
  assert_ne!(child0_account, hd_master_account);
  assert_ne!(child0_account, child1_account);

  // Interactive signing on derived child m/0/0.
  let hd_tx = secp256k1::transfer(BASE_CHAIN_ID, 3);
  let t_hd_sign = Instant::now();
  let child0_cggmp = secp256k1::threshold_sign_cggmp(&hd_shares, &hd_tx, Some(&[0, 0]));
  let hd_sign_ms = t_hd_sign.elapsed().as_millis();
  let child0_evm = secp256k1::evm_signature_for_account(child0_account, &hd_tx, &child0_cggmp);
  secp256k1::verify_eip1559_envelope(&hd_tx, child0_evm, child0_account, &child0_pk);
  assert_ne!(
    hd_tx
      .clone()
      .into_signed(child0_evm)
      .recover_signer()
      .unwrap(),
    hd_master_account
  );
  assert_ne!(
    hd_tx.into_signed(child0_evm).recover_signer().unwrap(),
    child1_account
  );

  // Path-bound presignature on derived child m/0/0 (RUSTSEC-2025-0128 remediation check):
  // path must be set BEFORE generate_presignature(); resulting presignature verifies only for m/0/0.
  let t_presig = Instant::now();
  let (presigs, commitments) = secp256k1::generate_presignatures(&hd_shares, Some(&[0, 0]));
  let hd_presig_ms = t_presig.elapsed().as_millis();
  let presig_tx = secp256k1::transfer(ETHEREUM_CHAIN_ID, 4);
  let presig_data = secp256k1::data_to_sign(&presig_tx);
  let partials: Vec<_> = presigs
    .into_iter()
    .map(|p| p.issue_partial_signature(presig_data))
    .collect();

  // Negative control: tampered partial signature rejected by PartialSignature::combine.
  let mut tampered_partials = partials.clone();
  tampered_partials[0].sigma += Scalar::one();
  assert!(PartialSignature::combine(&tampered_partials, &commitments, presig_data).is_none());

  let combined = PartialSignature::combine(&partials, &commitments, presig_data).unwrap();
  combined.verify(&child0_pk, &presig_data).unwrap();
  assert!(combined.verify(&hd_master_pk, &presig_data).is_err());
  assert!(combined.verify(&child1_pk, &presig_data).is_err());

  // Non-hardened child-export isolation hazard:
  // If a single derived child secret key x_child = x_master + shift is ever exported alongside
  // the public extended key (master pubkey + chain_code), anyone can recover x_master = x_child - shift.
  let x_master = reconstruct_secret_key(&hd_shares).unwrap();
  let epub = hd_shares[0].extended_public_key().unwrap();
  let mut shift = Scalar::<Secp256k1>::zero();
  let mut cur = epub;
  for idx in [0u32, 0u32] {
    let nh: NonHardenedIndex = idx.try_into().unwrap();
    let derived = Slip10::derive_public_shift(&cur, nh);
    shift += derived.shift;
    cur = derived.child_public_key;
  }
  let x_child = x_master.as_ref() + shift;
  assert_eq!(Point::generator() * x_child, child0_pk);
  let recovered_master = x_child - shift;
  assert_eq!(Point::generator() * recovered_master, *hd_master_pk);

  // Negative control: malicious coordinator feeds different messages to Device vs Recovery during signing.
  let equiv_id = secp256k1::execution_id();
  let indices: Vec<u16> = primary_shares.iter().map(|s| s.i).collect();
  let eth_data = secp256k1::data_to_sign(&secp256k1::transfer(ETHEREUM_CHAIN_ID, 99));
  let base_data = secp256k1::data_to_sign(&secp256k1::transfer(BASE_CHAIN_ID, 99));
  let equiv_results = round_based::sim::run_with_setup(&primary_shares, |i, party, key| {
    let data = if i == 0 { eth_data } else { base_data };
    let id = equiv_id;
    let idx = indices.clone();
    async move {
      cggmp24::signing(cggmp24::ExecutionId::new(&id), i, &idx, key)
        .sign(&mut rand_core::OsRng, party, &data)
        .await
    }
  })
  .unwrap()
  .into_vec();
  assert!(
    equiv_results.iter().all(Result::is_err),
    "signing message equivocation between signers must abort"
  );

  eprintln!(
    "metric=secp256k1_derivation core_no_hd_ms={no_hd_ms:?} core_hd_ms={hd_ms:?} core_no_hd_bytes={core_no_hd_bytes} core_hd_bytes={core_hd_bytes} primes_ms={primes_ms} aux_ms={aux_ms} aux_bytes={aux_bytes} full_key_share_bytes={full_key_share_bytes} primary_sign_ms={primary_sign_ms:?} secondary_sign_ms={secondary_sign_ms} hd_derive_two_us={derive_two_us} hd_sign_ms={hd_sign_ms} hd_presig_ms={hd_presig_ms}"
  );
}
