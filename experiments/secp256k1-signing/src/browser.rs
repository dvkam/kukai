//! Runs only with temporary keys inside the browser feasibility experiment.
use std::cell::RefCell;

use alloy_consensus::{SignableTransaction, TxEip1559};
use alloy_primitives::{Address, U256};
use cggmp24::{
  generic_ec::Point,
  key_share::{reconstruct_secret_key, AnyKeyShare},
  security_level::SecurityLevel128,
  supported_curves::Secp256k1,
  KeyShare, PartialSignature,
};
use rand_core::OsRng;
use wasm_bindgen::prelude::*;
use web_sys::Performance;

use super::{
  complete_key_shares, data_to_sign, dkg, evm_signature, generate_presignatures,
  threshold_sign_cggmp, transfer, DEVICE, RECOVERY,
};

thread_local! {
  static USER_SHARES: RefCell<Option<Vec<KeyShare<Secp256k1>>>> = const { RefCell::new(None) };
}

fn timed<T>(clock: &Performance, operation: impl FnOnce() -> T) -> (T, f64) {
  let start = clock.now();
  let output = operation();
  (output, clock.now() - start)
}

fn account(shares: &[KeyShare<Secp256k1>]) -> Address {
  let public = shares[0].shared_public_key().to_bytes(false);
  Address::from_raw_public_key(&public[1..])
}

fn check_evm_signature(
  shares: &[KeyShare<Secp256k1>],
  tx: &TxEip1559,
  signature: alloy_primitives::Signature,
) {
  let account = account(shares);
  assert_eq!(
    tx.clone().into_signed(signature).recover_signer().unwrap(),
    account
  );
  let mut changed_value = tx.clone();
  changed_value.value += U256::from(1);
  assert_ne!(
    changed_value
      .into_signed(signature)
      .recover_signer()
      .unwrap(),
    account
  );
  let mut changed_chain = tx.clone();
  changed_chain.chain_id = if tx.chain_id == 1 { 8453 } else { 1 };
  assert_ne!(
    changed_chain
      .into_signed(signature)
      .recover_signer()
      .unwrap(),
    account
  );
}

/// Generates one participant's safe-prime set in a dedicated Web Worker.
/// The JSON representation is experiment-only input to the in-process protocol simulator.
#[wasm_bindgen]
pub fn generate_prime_set_json() -> String {
  let primes = cggmp24::PregeneratedPrimes::<SecurityLevel128>::generate(&mut OsRng);
  serde_json::to_string(&primes).unwrap()
}

/// Generates one dealerless two-of-three key from worker-generated primes.
/// Keeps only the user quorum in memory and returns core DKG, auxiliary-protocol and reconstruction milliseconds.
#[wasm_bindgen]
pub fn run_setup(first_primes: String, second_primes: String, third_primes: String) -> Vec<f64> {
  let clock = web_sys::window().unwrap().performance().unwrap();
  let primes = [first_primes, second_primes, third_primes]
    .into_iter()
    .map(|json| serde_json::from_str::<cggmp24::PregeneratedPrimes>(&json).unwrap())
    .collect();
  let (cores, core_dkg) = timed(&clock, dkg);
  let (mut shares, auxiliary) = timed(&clock, || complete_key_shares(cores, primes));
  drop(shares.remove(1));
  assert_eq!(
    shares.iter().map(|share| share.i).collect::<Vec<_>>(),
    [DEVICE, RECOVERY]
  );

  let public = shares[0].shared_public_key();
  let (secret, reconstruction) = timed(&clock, || reconstruct_secret_key(&shares).unwrap());
  assert_eq!(Point::generator() * &secret, public);
  drop(secret);

  USER_SHARES.with(|cell| {
    cell.replace(Some(shares));
  });
  vec![core_dkg, auxiliary, reconstruction]
}

/// Signs one synthetic Ethereum transfer and one synthetic Base transfer with the stored user quorum.
/// Returns Ethereum then Base interactive-signing milliseconds.
#[wasm_bindgen]
pub fn run_signing_sample() -> Vec<f64> {
  let clock = web_sys::window().unwrap().performance().unwrap();
  USER_SHARES.with(|cell| {
    let borrowed = cell.borrow();
    let shares = borrowed.as_ref().expect("run_setup must complete first");
    [1, 8453]
      .into_iter()
      .map(|chain| {
        let tx = transfer(chain);
        let (cggmp_signature, elapsed) = timed(&clock, || threshold_sign_cggmp(shares, &tx));
        let signature = evm_signature(shares, &tx, cggmp_signature);
        check_evm_signature(shares, &tx, signature);
        elapsed
      })
      .collect()
  })
}

/// Generates one presignature set, then consumes it once for an Ethereum transfer.
/// Returns interactive presignature-generation milliseconds, then local issue-and-combine milliseconds.
#[wasm_bindgen]
pub fn run_presignature_sample() -> Vec<f64> {
  let clock = web_sys::window().unwrap().performance().unwrap();
  USER_SHARES.with(|cell| {
    let borrowed = cell.borrow();
    let shares = borrowed.as_ref().expect("run_setup must complete first");
    let ((presignatures, commitments), generation) =
      timed(&clock, || generate_presignatures(shares));
    let tx = transfer(1);
    let data = data_to_sign(&tx);
    let (signature, issue) = timed(&clock, || {
      let partials: Vec<_> = presignatures
        .into_iter()
        .map(|presignature| presignature.issue_partial_signature(data))
        .collect();
      PartialSignature::combine(&partials, &commitments, data).unwrap()
    });
    signature
      .verify(&shares[0].shared_public_key(), &data)
      .unwrap();
    let evm = evm_signature(shares, &tx, signature);
    check_evm_signature(shares, &tx, evm);
    vec![generation, issue]
  })
}
