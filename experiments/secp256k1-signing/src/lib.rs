use alloy_consensus::{SignableTransaction, TxEip1559};
use alloy_primitives::{Address, Signature, TxKind, B256, U256};
use cggmp24::{
  generic_ec::curves::Secp256k1 as Secp256k1Curve,
  key_share::{AnyKeyShare, IncompleteKeyShare},
  signing::{Presignature, PresignaturePublicData},
  suite::{Secp256k1, SecurityLevel128},
  DataToSign, KeyShare, PregeneratedPrimes,
};
use rand_core::{OsRng, RngCore};
use sha3::{Digest, Keccak256};

pub const DEVICE: u16 = 0;
pub const RECOVERY: u16 = 2;
pub const PARTICIPANTS: u16 = 3;
pub const THRESHOLD: u16 = 2;
pub const EXIT_CHALLENGE_DOMAIN: &[u8] = b"kukai-exit-challenge-v1:secp256k1:";

pub fn exit_challenge_message(account: &[u8], challenge: &[u8]) -> Result<Vec<u8>, &'static str> {
  if account.len() != 20 {
    return Err("expected 20-byte pinned account");
  }
  if challenge.len() != 32 {
    return Err("expected 32-byte challenge");
  }
  let mut message = Vec::with_capacity(EXIT_CHALLENGE_DOMAIN.len() + 20 + 32);
  message.extend_from_slice(EXIT_CHALLENGE_DOMAIN);
  message.extend_from_slice(account);
  message.extend_from_slice(challenge);
  Ok(message)
}

pub fn execution_id() -> [u8; 32] {
  let mut id = [0; 32];
  OsRng.fill_bytes(&mut id);
  id
}

pub fn dkg() -> Vec<IncompleteKeyShare<Secp256k1Curve>> {
  let id = execution_id();
  let shares = round_based::sim::run(PARTICIPANTS, |i, party| async move {
    cggmp24::keygen::<Secp256k1>(cggmp24::ExecutionId::new(&id), i, PARTICIPANTS)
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
  cores: Vec<IncompleteKeyShare<Secp256k1Curve>>,
  primes: Vec<PregeneratedPrimes<SecurityLevel128>>,
) -> Vec<KeyShare<Secp256k1>> {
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

pub fn transfer(chain_id: u64) -> TxEip1559 {
  TxEip1559 {
    chain_id,
    nonce: 7,
    gas_limit: 21_000,
    max_fee_per_gas: 2_000_000_000,
    max_priority_fee_per_gas: 1_000_000_000,
    to: TxKind::Call(Address::from([0x11; 20])),
    value: U256::from(1),
    ..Default::default()
  }
}

pub fn exit_fixture_transfer(chain_id: u64, nonce: u64) -> Result<TxEip1559, &'static str> {
  if !matches!(chain_id, 1 | 8453) {
    return Err("expected Ethereum or Base fixture chain ID");
  }
  let mut tx = transfer(chain_id);
  tx.nonce = nonce;
  Ok(tx)
}

pub fn data_to_sign(tx: &TxEip1559) -> DataToSign<Secp256k1> {
  let mut preimage = Vec::new();
  tx.encode_for_signing(&mut preimage);
  DataToSign::from_different_digest(Keccak256::new_with_prefix(&preimage))
}

pub fn threshold_sign_cggmp(
  shares: &[KeyShare<Secp256k1>],
  tx: &TxEip1559,
) -> cggmp24::Signature<Secp256k1> {
  let data = data_to_sign(tx);
  let id = execution_id();
  let indices: Vec<_> = shares.iter().map(|share| share.i).collect();
  let indices = &indices;
  let signature = round_based::sim::run_with_setup(shares, |i, party, key| async move {
    cggmp24::signing(cggmp24::ExecutionId::new(&id), i, indices, key)
      .sign(&mut OsRng, party, &data)
      .await
  })
  .unwrap()
  .expect_ok()
  .expect_eq();
  signature
    .verify(&shares[0].shared_public_key(), &data)
    .unwrap();
  signature
}

pub fn generate_presignatures(
  shares: &[KeyShare<Secp256k1>],
) -> (
  Vec<Presignature<Secp256k1>>,
  PresignaturePublicData<Secp256k1Curve>,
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

pub fn evm_signature(
  shares: &[KeyShare<Secp256k1>],
  tx: &TxEip1559,
  signature: cggmp24::Signature<Secp256k1>,
) -> Signature {
  let public = shares[0].shared_public_key().to_bytes(false);
  let account = Address::from_raw_public_key(&public[1..]);
  [false, true]
    .into_iter()
    .map(|parity| {
      Signature::from_scalars_and_parity(
        B256::from_slice(&signature.r.to_be_bytes()),
        B256::from_slice(&signature.s.to_be_bytes()),
        parity,
      )
    })
    .find(|sig| sig.recover_address_from_prehash(&tx.signature_hash()).ok() == Some(account))
    .expect("threshold signature must recover the DKG account")
}

pub fn threshold_sign(shares: &[KeyShare<Secp256k1>], tx: &TxEip1559) -> Signature {
  evm_signature(shares, tx, threshold_sign_cggmp(shares, tx))
}

pub mod tezos;

#[cfg(target_arch = "wasm32")]
mod browser;
#[cfg(target_arch = "wasm32")]
mod device;
