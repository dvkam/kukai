use std::time::Instant;

use alloy_consensus::TxEip1559;
use alloy_primitives::Signature;
use cggmp24::{
  generic_ec::{curves::Secp256k1 as Secp256k1Curve, Scalar, SecretScalar},
  key_share::Validate,
  signing::{msg::Msg, Presignature, SigningError},
  suite::Secp256k1,
  DataToSign, KeyShare, Signature as CggmpSignature,
};
use rand_core::OsRng;
use round_based::{
  sim::Simulation,
  state_machine::{wrap_protocol, ProceedResult, StateMachine},
  Incoming, Outgoing,
};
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

/// A signer that replaces one of its two range proofs with the valid proof for the other statement.
struct InvalidRangeProof<S> {
  signer: S,
  proof: u8,
}

impl<S: StateMachine<Msg = Msg<Secp256k1>>> StateMachine for InvalidRangeProof<S> {
  type Output = S::Output;
  type Msg = S::Msg;

  fn proceed(&mut self) -> ProceedResult<Self::Output, Self::Msg> {
    let mut step = self.signer.proceed();
    if let ProceedResult::SendMsg(Outgoing {
      msg: Msg::Round1b(proofs),
      ..
    }) = &mut step
    {
      if self.proof == 0 {
        proofs.psi0 = proofs.psi1.clone();
      } else {
        proofs.psi1 = proofs.psi0.clone();
      }
    }
    step
  }

  fn received_msg(&mut self, msg: Incoming<Self::Msg>) -> Result<(), Incoming<Self::Msg>> {
    self.signer.received_msg(msg)
  }
}

/// Both signers send the invalid proof, so that neither waits forever for the other after rejecting it.
pub fn sign_with_invalid_range_proofs(
  shares: &[KeyShare<Secp256k1>],
  proof: u8,
) -> Vec<Result<CggmpSignature<Secp256k1>, SigningError>> {
  let id = execution_id();
  let data = DataToSign::digest(b"invalid range proof probe");
  let indices: Vec<_> = shares.iter().map(|share| share.i).collect();
  let (id, data, indices) = (&id, &data, &indices);
  let mut simulation = Simulation::empty();
  for (i, share) in (0..).zip(shares) {
    let signer = wrap_protocol(move |party| async move {
      cggmp24::signing(cggmp24::ExecutionId::new(id), i, indices, share)
        .sign(&mut OsRng, party, data)
        .await
    });
    simulation.add_party(InvalidRangeProof { signer, proof });
  }
  simulation.run().unwrap().into_vec()
}

pub fn restore_presignature(stored: &[u8]) -> Presignature<Secp256k1> {
  Presignature::dangerous_from_wire(serde_json::from_slice(stored).unwrap())
}

/// Reads the factor, which any signer can compute, off a copy with known secrets: nonce 1 and key 0.
pub fn rerandomization_factor(
  stored: &[u8],
  data: DataToSign<Secp256k1>,
) -> Scalar<Secp256k1Curve> {
  let secret = |mut value| serde_json::to_value(SecretScalar::new(&mut value)).unwrap();
  let mut known: serde_json::Value = serde_json::from_slice(stored).unwrap();
  known["tilde_k"] = secret(Scalar::<Secp256k1Curve>::one());
  known["tilde_chi"] = secret(Scalar::zero());
  let partial = restore_presignature(known.to_string().as_bytes()).issue_partial_signature(data);
  data.to_scalar() * partial.sigma.invert().unwrap()
}
