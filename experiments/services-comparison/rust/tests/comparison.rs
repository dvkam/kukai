use serde_json::Value;
use wallet_services_comparison_experiment::{
  state_machine::{RecoveryState, SigningState, TransitionError},
  tezos_codec::{
    decode_blsig_b58check, decode_branch_b58check, decode_unsigned_op_strict, encode_unsigned_op,
    tezos_generic_digest, CodecError, ContractAddress, ImplicitAddress, PublicKey, RevealOp,
    TransactionOp, UnsignedManagerOp,
  },
};

fn decode_hex(hex: &str) -> Vec<u8> {
  assert!(hex.len().is_multiple_of(2));
  (0..hex.len())
    .step_by(2)
    .map(|i| u8::from_str_radix(&hex[i..i + 2], 16).expect("valid hex"))
    .collect()
}

fn encode_hex(bytes: &[u8]) -> String {
  let mut out = String::with_capacity(bytes.len() * 2);
  for b in bytes {
    use std::fmt::Write;
    let _ = write!(&mut out, "{b:02x}");
  }
  out
}

fn run_signing_step(state: SigningState, step: &str) -> Result<SigningState, TransitionError> {
  if let Some(arg) = step.strip_prefix("mutate_payload:") {
    return state.mutate_payload(arg.parse().expect("u64"));
  }
  if let Some(arg) = step.strip_prefix("mutate_chain:") {
    return state.mutate_chain(arg.parse().expect("u64"));
  }
  if let Some(arg) = step.strip_prefix("drift_sim_block:") {
    return state.drift_sim_block(arg.parse().expect("u64"));
  }
  match step {
    "tick" => state.tick(),
    "approve" => state.approve(),
    "ios_confirm" => state.ios_confirm(),
    "switch_epoch" => state.switch_epoch(),
    "revoke_web" => state.revoke_web(),
    "revoke_ios" => state.revoke_ios(),
    "bump_gen" => state.bump_gen(),
    "release" => state.release(),
    other => panic!("unknown signing step: {other}"),
  }
}

fn run_recovery_step(state: RecoveryState, step: &str) -> Result<RecoveryState, TransitionError> {
  match step {
    "tick" => state.tick(),
    "object" => state.object(),
    "complete" => state.complete(),
    other => panic!("unknown recovery step: {other}"),
  }
}

#[test]
fn frozen_signing_vectors_match_and_preserve_invariants() {
  let raw = include_str!("../../vectors.json");
  let doc: Value = serde_json::from_str(raw).expect("valid vectors.json");
  let vectors = doc["signing_vectors"].as_array().expect("signing_vectors");
  assert_eq!(vectors.len(), 15);

  for case in vectors {
    let name = case["name"].as_str().unwrap();
    let init = &case["init"];
    let mut state = SigningState::new(
      init["approval_lifetime"].as_u64().unwrap(),
      init["sim_max_age"].as_u64().unwrap(),
      init["req_chain"].as_u64().unwrap(),
      init["req_payload"].as_u64().unwrap(),
      init["req_sim_block"].as_u64().unwrap(),
      init["requires_ios"].as_bool().unwrap(),
    );
    assert!(state.safety_invariants_hold(), "{name}: init invariant");

    let steps = case["steps"].as_array().unwrap();
    let mut last_err: Option<TransitionError> = None;
    for (idx, step) in steps.iter().enumerate() {
      let step_str = step.as_str().unwrap();
      match run_signing_step(state, step_str) {
        Ok(next) => {
          assert!(
            next.safety_invariants_hold(),
            "{name}: step {idx} invariant"
          );
          state = next;
        }
        Err(err) => {
          assert_eq!(
            idx,
            steps.len() - 1,
            "{name}: unexpected early error {err:?} at step {idx}"
          );
          last_err = Some(err);
        }
      }
    }

    let expected = case["expected"].as_str().unwrap();
    if expected == "ok_released" {
      assert!(last_err.is_none(), "{name}: expected ok, got {last_err:?}");
      assert!(state.released.present, "{name}: expected released");
      assert_eq!(state.release_count, 1, "{name}: release_count");
    } else if let Some(err_name) = expected.strip_prefix("err:") {
      let err = last_err.unwrap_or_else(|| panic!("{name}: expected {expected}, got Ok"));
      assert_eq!(format!("{err:?}"), err_name, "{name}: error variant");
    } else {
      panic!("{name}: unknown expected {expected}");
    }
  }
}

#[test]
fn frozen_recovery_vectors_match_and_preserve_invariants() {
  let raw = include_str!("../../vectors.json");
  let doc: Value = serde_json::from_str(raw).expect("valid vectors.json");
  let vectors = doc["recovery_vectors"]
    .as_array()
    .expect("recovery_vectors");
  assert_eq!(vectors.len(), 7);

  for case in vectors {
    let name = case["name"].as_str().unwrap();
    let init = &case["init"];
    let mut state = RecoveryState::new(
      init["base_delay"].as_u64().unwrap(),
      init["dispute_delay"].as_u64().unwrap(),
      init["has_factor"].as_bool().unwrap(),
    );
    assert!(state.safety_invariants_hold(), "{name}: init invariant");

    let steps = case["steps"].as_array().unwrap();
    let mut last_err: Option<TransitionError> = None;
    for (idx, step) in steps.iter().enumerate() {
      let step_str = step.as_str().unwrap();
      match run_recovery_step(state, step_str) {
        Ok(next) => {
          assert!(
            next.safety_invariants_hold(),
            "{name}: step {idx} invariant"
          );
          state = next;
        }
        Err(err) => {
          assert_eq!(
            idx,
            steps.len() - 1,
            "{name}: unexpected early error {err:?} at step {idx}"
          );
          last_err = Some(err);
        }
      }
    }

    let expected = case["expected"].as_str().unwrap();
    if let Some(tick_str) = expected.strip_prefix("ok_completed:") {
      let expected_tick: u64 = tick_str.parse().unwrap();
      assert!(last_err.is_none(), "{name}: expected ok, got {last_err:?}");
      assert_eq!(
        state.completed_at,
        Some(expected_tick),
        "{name}: completed_at"
      );
    } else if let Some(err_name) = expected.strip_prefix("err:") {
      let err = last_err.unwrap_or_else(|| panic!("{name}: expected {expected}, got Ok"));
      assert_eq!(format!("{err:?}"), err_name, "{name}: error variant");
    } else {
      panic!("{name}: unknown expected {expected}");
    }
  }
}

#[test]
fn tezos_codec_matches_frozen_octez_and_taquito_vectors() {
  let raw = include_str!("../../vectors.json");
  let doc: Value = serde_json::from_str(raw).expect("valid vectors.json");
  let vectors = doc["tezos_encoding_vectors"]
    .as_array()
    .expect("tezos_encoding_vectors");
  assert_eq!(vectors.len(), 8);

  for case in vectors {
    let name = case["name"].as_str().unwrap();
    let op_json = &case["operation"];
    let expected_hex = case["expected_hex"].as_str().unwrap();
    let branch = decode_branch_b58check(op_json["branch"].as_str().unwrap()).unwrap();
    let source = ImplicitAddress::from_b58check(op_json["source"].as_str().unwrap()).unwrap();
    let fee: u128 = op_json["fee"].as_str().unwrap().parse().unwrap();
    let counter: u128 = op_json["counter"].as_str().unwrap().parse().unwrap();
    let gas_limit: u128 = op_json["gas_limit"].as_str().unwrap().parse().unwrap();
    let storage_limit: u128 = op_json["storage_limit"].as_str().unwrap().parse().unwrap();

    let op = match op_json["kind"].as_str().unwrap() {
      "transaction" => UnsignedManagerOp::Transaction(TransactionOp {
        branch,
        source,
        fee,
        counter,
        gas_limit,
        storage_limit,
        amount: op_json["amount"].as_str().unwrap().parse().unwrap(),
        destination: ContractAddress::from_b58check(op_json["destination"].as_str().unwrap())
          .unwrap(),
      }),
      "reveal" => UnsignedManagerOp::Reveal(RevealOp {
        branch,
        source,
        fee,
        counter,
        gas_limit,
        storage_limit,
        public_key: PublicKey::from_b58check(op_json["public_key"].as_str().unwrap()).unwrap(),
        proof: op_json["proof"]
          .as_str()
          .map(|p| decode_blsig_b58check(p).unwrap()),
      }),
      other => panic!("unknown kind: {other}"),
    };

    let encoded = encode_unsigned_op(&op);
    assert_eq!(
      encode_hex(&encoded),
      expected_hex,
      "{name}: encode mismatch"
    );

    let decoded = decode_unsigned_op_strict(&encoded).expect("strict decode");
    assert_eq!(decoded, op, "{name}: roundtrip decode mismatch");
    assert_eq!(
      encode_unsigned_op(&decoded),
      encoded,
      "{name}: canonical re-encode mismatch"
    );
  }
}

#[test]
fn tezos_codec_matches_existing_synthetic_json_directly() {
  let synthetic_raw = include_str!("../../../tezos-encoding/synthetic.json");
  let synthetic: Value = serde_json::from_str(synthetic_raw).expect("valid synthetic.json");
  let branch = decode_branch_b58check(synthetic["branch"].as_str().unwrap()).unwrap();
  let tx = &synthetic["transaction"];
  let source = ImplicitAddress::from_b58check(tx["source"].as_str().unwrap()).unwrap();

  for kind in ["tz1", "tz5"] {
    let entry = &synthetic["destinations"][kind];
    let op = UnsignedManagerOp::Transaction(TransactionOp {
      branch,
      source,
      fee: tx["fee"].as_str().unwrap().parse().unwrap(),
      counter: tx["counter"].as_str().unwrap().parse().unwrap(),
      gas_limit: tx["gas_limit"].as_str().unwrap().parse().unwrap(),
      storage_limit: tx["storage_limit"].as_str().unwrap().parse().unwrap(),
      amount: tx["amount"].as_str().unwrap().parse().unwrap(),
      destination: ContractAddress::from_b58check(entry["destination"].as_str().unwrap()).unwrap(),
    });
    let encoded = encode_unsigned_op(&op);
    assert_eq!(
      encode_hex(&encoded),
      entry["expected"].as_str().unwrap(),
      "synthetic.json {kind} mismatch"
    );
  }
}

#[test]
fn tezos_codec_rejects_malformed_and_non_canonical_inputs() {
  let synthetic_raw = include_str!("../../../tezos-encoding/synthetic.json");
  let synthetic: Value = serde_json::from_str(synthetic_raw).expect("valid synthetic.json");
  let transfer_hex = synthetic["destinations"]["tz1"]["expected"]
    .as_str()
    .unwrap();
  let transfer_bytes = decode_hex(transfer_hex);

  // 1. Truncated before parameters flag.
  assert_eq!(
    decode_unsigned_op_strict(&transfer_bytes[..transfer_bytes.len() - 1]),
    Err(CodecError::Truncated)
  );

  // 2. Trailing byte after canonical parameters flag.
  let mut trailing = transfer_bytes.clone();
  trailing.push(0x00);
  assert_eq!(
    decode_unsigned_op_strict(&trailing),
    Err(CodecError::TrailingBytes)
  );

  // 3. Explicit default Unit parameters (issue #30 approval-binding distinction).
  let mut explicit_unit = transfer_bytes[..transfer_bytes.len() - 1].to_vec();
  explicit_unit.extend_from_slice(&[0xff, 0x00, 0x00, 0x00, 0x00, 0x02, 0x03, 0x0b]);
  assert_eq!(
    decode_unsigned_op_strict(&explicit_unit),
    Err(CodecError::NonCanonicalDefaultUnitParameters)
  );
  // Watermarked digests differ between canonical and explicit default Unit bytes.
  assert_ne!(
    tezos_generic_digest(&transfer_bytes),
    tezos_generic_digest(&explicit_unit)
  );

  // 4. Non-canonical Zarith integer (leading zero continuation byte on counter: 0x81 0x00 instead of 0x01).
  let mut non_canon_zarith = Vec::new();
  non_canon_zarith.extend_from_slice(&transfer_bytes[..56]); // up to counter
  non_canon_zarith.extend_from_slice(&[0x81, 0x00]); // non-canonical 1
  non_canon_zarith.extend_from_slice(&transfer_bytes[57..]);
  assert_eq!(
    decode_unsigned_op_strict(&non_canon_zarith),
    Err(CodecError::NonCanonicalZarith)
  );

  // 5. Naturals beyond the Octez limits: fee and amount are int64 mutez, all naturals fit 10 bytes.
  let decoded = decode_unsigned_op_strict(&transfer_bytes).unwrap();
  let UnsignedManagerOp::Transaction(tx) = decoded else {
    panic!("transfer expected")
  };
  let with = |fee, counter, amount| {
    decode_unsigned_op_strict(&encode_unsigned_op(&UnsignedManagerOp::Transaction(
      TransactionOp {
        fee,
        counter,
        amount,
        ..tx.clone()
      },
    )))
  };
  let max_mutez = i64::MAX as u128;
  assert!(with(max_mutez, (1 << 70) - 1, max_mutez).is_ok());
  for (fee, counter, amount) in [
    (max_mutez + 1, 1, 1),
    (1, 1 << 70, 1),
    (1, 1, max_mutez + 1),
  ] {
    assert_eq!(with(fee, counter, amount), Err(CodecError::ZarithOverflow));
  }

  // Gas is bounded in both operation kinds, and a reveal has the same fee limit.
  let max_gas = ((1 << 62) - 2) / 1000;
  let reveal = |fee, gas_limit| {
    let op = UnsignedManagerOp::Reveal(RevealOp {
      branch: tx.branch,
      source: tx.source,
      fee,
      counter: 1,
      gas_limit,
      storage_limit: 0,
      public_key: PublicKey::Bls([0x44; 48]),
      proof: Some([0x55; 96]),
    });
    encode_unsigned_op(&op)
  };
  let transfer = |gas_limit, destination| {
    encode_unsigned_op(&UnsignedManagerOp::Transaction(TransactionOp {
      gas_limit,
      destination,
      ..tx.clone()
    }))
  };
  for (accepted, refused) in [
    (reveal(max_mutez, 1), reveal(max_mutez + 1, 1)),
    (reveal(1, max_gas), reveal(1, max_gas + 1)),
    (
      transfer(max_gas, tx.destination),
      transfer(max_gas + 1, tx.destination),
    ),
  ] {
    assert!(decode_unsigned_op_strict(&accepted).is_ok());
    assert_eq!(
      decode_unsigned_op_strict(&refused),
      Err(CodecError::ZarithOverflow)
    );
  }

  // KT1 padding, proof length and unsupported parameters.
  let mut padded = transfer(1, ContractAddress::Originated([0xa5; 20]));
  let padding = padded.len() - 2;
  padded[padding] = 0x01;
  assert_eq!(
    decode_unsigned_op_strict(&padded),
    Err(CodecError::NonZeroKt1Padding)
  );
  let mut long_proof = reveal(1, 1);
  let length = long_proof.len() - 97;
  long_proof[length] = 97;
  long_proof.push(0x55);
  assert_eq!(
    decode_unsigned_op_strict(&long_proof),
    Err(CodecError::InvalidProofLength(97))
  );
  let mut call = transfer_bytes[..transfer_bytes.len() - 1].to_vec();
  call.extend_from_slice(&[0xff, 0x02, 0x00, 0x00, 0x00, 0x02, 0x03, 0x0b]);
  assert_eq!(
    decode_unsigned_op_strict(&call),
    Err(CodecError::UnsupportedParameters)
  );
  // Blake2b-256(0x03 || bytes), computed with Python hashlib.
  assert_eq!(
    encode_hex(&tezos_generic_digest(&transfer_bytes)),
    "66c934765afa7fe74e501bb6515ecfdd3fd7688e6bdbef4e7c8fff3f80d6bfa7"
  );

  // 6. Unknown implicit source tag (0x05).
  let mut bad_tag = transfer_bytes.clone();
  bad_tag[33] = 0x05;
  assert_eq!(
    decode_unsigned_op_strict(&bad_tag),
    Err(CodecError::UnknownImplicitTag(0x05))
  );
}
