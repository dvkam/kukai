use std::time::Instant;

use alloy_consensus::TxEip1559;
use alloy_primitives::Signature;
use cggmp24::{key_share::Validate, supported_curves::Secp256k1, KeyShare};
use rand_core::OsRng;
use wallet_secp256k1_signing_experiment::{complete_key_shares, threshold_sign as sign};
pub use wallet_secp256k1_signing_experiment::{dkg, execution_id, transfer};

pub struct MultiexpPrecomputation {
  pub shares: Vec<KeyShare<Secp256k1>>,
  pub serialized_bytes_before: usize,
  pub serialized_bytes_after: usize,
  pub multiexp_table_bytes_per_share: usize,
}

pub fn precompute_multiexp_tables(shares: &[KeyShare<Secp256k1>]) -> MultiexpPrecomputation {
  assert!(!shares.is_empty());
  let serialized_bytes_before = serde_json::to_vec(shares).unwrap().len();
  let optimized: Vec<_> = shares
    .iter()
    .map(|share| {
      let mut dirty = share.clone().into_inner();
      dirty.aux.precompute_multiexp_tables().unwrap();
      dirty.validate().unwrap()
    })
    .collect();
  let table_sizes: Vec<_> = optimized
    .iter()
    .map(|share| share.aux.multiexp_tables_size())
    .collect();
  assert!(table_sizes.iter().all(|size| *size == table_sizes[0]));
  MultiexpPrecomputation {
    serialized_bytes_after: serde_json::to_vec(&optimized).unwrap().len(),
    multiexp_table_bytes_per_share: table_sizes[0],
    shares: optimized,
    serialized_bytes_before,
  }
}

pub fn complete_dkg() -> Vec<cggmp24::KeyShare<Secp256k1>> {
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
  let shares = complete_key_shares(cores, primes);
  eprintln!(
    "phase=auxiliary elapsed_ms={}",
    started.elapsed().as_millis()
  );
  shares
}

pub fn threshold_sign(shares: &[cggmp24::KeyShare<Secp256k1>], tx: &TxEip1559) -> Signature {
  let started = Instant::now();
  let signature = sign(shares, tx);
  eprintln!(
    "phase=sign chain_id={} elapsed_ms={}",
    tx.chain_id,
    started.elapsed().as_millis()
  );
  signature
}
