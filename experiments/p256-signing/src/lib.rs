pub mod tezos;

use cggmp24::{
  generic_ec::curves::Secp256r1 as P256Curve,
  key_share::{AnyKeyShare, IncompleteKeyShare},
  signing::{Presignature, PresignaturePublicData},
  suite::{Secp256r1, SecurityLevel128},
  DataToSign, KeyShare, PregeneratedPrimes,
};
use rand_core::{OsRng, RngCore};

pub const DEVICE: u16 = 0;
pub const SERVICE: u16 = 1;
pub const RECOVERY: u16 = 2;
pub const PARTICIPANTS: u16 = 3;
pub const THRESHOLD: u16 = 2;

pub fn execution_id() -> [u8; 32] {
  let mut id = [0; 32];
  OsRng.fill_bytes(&mut id);
  id
}

pub fn dkg() -> Vec<IncompleteKeyShare<P256Curve>> {
  let id = execution_id();
  let shares = round_based::sim::run(PARTICIPANTS, |i, party| async move {
    cggmp24::keygen::<Secp256r1>(cggmp24::ExecutionId::new(&id), i, PARTICIPANTS)
      .set_threshold(THRESHOLD)
      .start(&mut OsRng, party)
      .await
  })
  .unwrap()
  .expect_ok()
  .into_vec();
  for share in &shares {
    assert_eq!(share.shared_public_key(), shares[0].shared_public_key());
    assert_eq!(share.min_signers(), THRESHOLD);
  }
  shares
}

pub fn complete_key_shares(
  cores: Vec<IncompleteKeyShare<P256Curve>>,
  primes: Vec<PregeneratedPrimes<SecurityLevel128>>,
) -> Vec<KeyShare<Secp256r1>> {
  assert_eq!(cores.len(), usize::from(PARTICIPANTS));
  assert_eq!(primes.len(), usize::from(PARTICIPANTS));
  let id = execution_id();
  let auxiliary = round_based::sim::run_with_setup(primes, |i, party, primes| async move {
    cggmp24::aux_info_gen(cggmp24::ExecutionId::new(&id), i, PARTICIPANTS, primes)
      .start(&mut OsRng, party)
      .await
  })
  .unwrap()
  .expect_ok()
  .into_vec();
  cores
    .into_iter()
    .zip(auxiliary)
    .map(|parts| cggmp24::KeyShare::from_parts(parts).unwrap())
    .collect()
}

pub fn threshold_sign_data(
  shares: &[KeyShare<Secp256r1>],
  data: &DataToSign<Secp256r1>,
) -> cggmp24::Signature<Secp256r1> {
  let id = execution_id();
  let indices: Vec<_> = shares.iter().map(|share| share.i).collect();
  let indices = &indices;
  let signature = round_based::sim::run_with_setup(shares, |i, party, key| async move {
    cggmp24::signing(cggmp24::ExecutionId::new(&id), i, indices, key)
      .sign(&mut OsRng, party, data)
      .await
  })
  .unwrap()
  .expect_ok()
  .expect_eq();
  signature
    .verify(&shares[0].shared_public_key(), data)
    .unwrap();
  signature
}

pub fn generate_presignatures(
  shares: &[KeyShare<Secp256r1>],
) -> (
  Vec<Presignature<Secp256r1>>,
  PresignaturePublicData<P256Curve>,
) {
  let id = execution_id();
  let indices: Vec<_> = shares.iter().map(|share| share.i).collect();
  let indices = &indices;
  let output = round_based::sim::run_with_setup(shares, |i, party, key| async move {
    cggmp24::signing(cggmp24::ExecutionId::new(&id), i, indices, key)
      .generate_presignature(&mut OsRng, party)
      .await
  })
  .unwrap()
  .expect_ok()
  .into_vec();
  let (presignatures, public_data): (Vec<_>, Vec<_>) = output.into_iter().unzip();
  let commitments = public_data.first().unwrap().clone();
  assert!(public_data.iter().all(|item| item == &commitments));
  (presignatures, commitments)
}
