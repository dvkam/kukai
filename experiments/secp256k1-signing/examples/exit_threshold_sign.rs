use std::{
  env,
  error::Error,
  fs,
  io::{self, Write},
  process::ExitCode,
};

use alloy_consensus::{SignableTransaction, TxEnvelope};
use alloy_eips::eip2718::Encodable2718;
use alloy_primitives::Address;
use cggmp24::{key_share::AnyKeyShare, suite::Secp256k1, DataToSign, KeyShare};
use k256::ecdsa::Signature as K256Signature;
use rand_core::OsRng;
use sha3::{Digest, Keccak256};
use wallet_secp256k1_signing_experiment::{
  execution_id, exit_challenge_message, exit_fixture_transfer, threshold_sign, DEVICE,
  PARTICIPANTS, RECOVERY, THRESHOLD,
};

fn read_share(file: &str, role: u16) -> Result<KeyShare<Secp256k1>, Box<dyn Error>> {
  let bytes = fs::read(file).map_err(|error| format!("{file}: {error}"))?;
  let share: KeyShare<Secp256k1> =
    serde_json::from_slice(&bytes).map_err(|_| format!("invalid {file} key share"))?;
  if share.i != role || share.n() != PARTICIPANTS || share.min_signers() != THRESHOLD {
    return Err(format!("unexpected {file} role or quorum").into());
  }
  Ok(share)
}

/// A share stays valid on its own when its auxiliary data is damaged or comes from another run.
/// Signing can then abort in one party only, and the in-process simulator waits for it forever.
/// Compare just the two signing roles, so damage to the unused service entry cannot block an exit.
fn same_auxiliary_data(left: &KeyShare<Secp256k1>, right: &KeyShare<Secp256k1>) -> bool {
  [DEVICE, RECOVERY].into_iter().map(usize::from).all(|role| {
    let (a, b) = (
      &left.aux.pedersen_params[role],
      &right.aux.pedersen_params[role],
    );
    left.aux.N[role] == right.aux.N[role] && a.hat_N == b.hat_N && a.s == b.s && a.t == b.t
  })
}

type Quorum = (Vec<u8>, Vec<KeyShare<Secp256k1>>);

fn load_quorum() -> Result<Quorum, Box<dyn Error>> {
  let account = fs::read("account").map_err(|error| format!("account: {error}"))?;
  let device = read_share("device", DEVICE)?;
  let recovery = read_share("recovery", RECOVERY)?;
  let public = device.shared_public_key();
  if recovery.shared_public_key() != public {
    return Err("retained shares represent different keys".into());
  }
  if Address::from_raw_public_key(&public.to_bytes(false)[1..]).as_slice() != account {
    return Err("retained shares differ from expected account".into());
  }
  if !same_auxiliary_data(&device, &recovery) {
    return Err("retained shares carry different auxiliary data".into());
  }
  Ok((account, vec![device, recovery]))
}

fn sign_tx(chain: u64, nonce: u64) -> Result<(), Box<dyn Error>> {
  let transaction = exit_fixture_transfer(chain, nonce)?;
  let (_, shares) = load_quorum()?;
  // Threshold signing with the retained user quorum: never reconstructs the private key.
  let signature = threshold_sign(&shares, &transaction);
  let envelope: TxEnvelope = transaction.into_signed(signature).into();
  io::stdout().write_all(&envelope.encoded_2718())?;
  Ok(())
}

fn sign_challenge() -> Result<(), Box<dyn Error>> {
  let (account, shares) = load_quorum()?;
  let challenge = fs::read("challenge").map_err(|error| format!("challenge: {error}"))?;
  let message = exit_challenge_message(&account, &challenge)?;
  let data = DataToSign::from_different_digest(Keccak256::new_with_prefix(&message));
  let id = execution_id();
  let indices: Vec<_> = shares.iter().map(|share| share.i).collect();
  let indices = &indices;
  let signature = round_based::sim::run_with_setup(&shares, |i, party, key| async move {
    cggmp24::signing(cggmp24::ExecutionId::new(&id), i, indices, key)
      .sign(&mut OsRng, party, &data)
      .await
  })
  .map_err(|error| format!("threshold signing runner failed: {error:?}"))?
  .expect_ok()
  .expect_eq();
  signature
    .verify(&shares[0].shared_public_key(), &data)
    .map_err(|_| "threshold challenge signature failed self-check")?;
  let r: [u8; 32] = signature.r.to_be_bytes().as_ref().try_into()?;
  let s: [u8; 32] = signature.s.to_be_bytes().as_ref().try_into()?;
  let raw = K256Signature::from_scalars(r, s)?;
  let canonical = raw.normalize_s().unwrap_or(raw);
  io::stdout().write_all(&canonical.to_bytes())?;
  Ok(())
}

fn run() -> Result<(), Box<dyn Error>> {
  let arguments: Vec<_> = env::args().skip(1).collect();
  match arguments.as_slice() {
    [verb, chain, nonce] if verb == "tx" => sign_tx(chain.parse()?, nonce.parse()?),
    [verb] if verb == "challenge" => sign_challenge(),
    _ => Err("usage: exit_threshold_sign tx CHAIN NONCE | challenge".into()),
  }
}

fn main() -> ExitCode {
  match run() {
    Ok(()) => ExitCode::SUCCESS,
    Err(error) => {
      eprintln!("{error}");
      ExitCode::FAILURE
    }
  }
}
