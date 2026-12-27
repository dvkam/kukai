use std::collections::VecDeque;

use alloy_consensus::{transaction::SignerRecoverable, SignableTransaction, TxEip1559, TxEnvelope};
use alloy_eips::eip2718::{Decodable2718, Encodable2718};
use alloy_primitives::{Address, Signature, TxKind, B256, U256};
use cggmp24::{
  generic_ec::{curves::Secp256k1 as Secp256k1Curve, NonZero, Point, Scalar},
  hd_wallet::{HdWallet, NonHardenedIndex, Slip10},
  key_share::{AnyKeyShare, AuxInfo, IncompleteKeyShare},
  signing::{Presignature, PresignaturePublicData},
  suite::{Secp256k1, SecurityLevel128},
  DataToSign, KeyShare, PregeneratedPrimes,
};
use rand_core::{OsRng, RngCore};
use round_based::{
  state_machine::{ProceedResult, StateMachine},
  Incoming, MessageDestination, MessageType, PartyIndex,
};
use sha3::{Digest, Keccak256};

pub const DEVICE: u16 = 0;
pub const SERVICE: u16 = 1;
pub const RECOVERY: u16 = 2;
pub const PARTICIPANTS: u16 = 3;
pub const THRESHOLD: u16 = 2;
pub const ETHEREUM_CHAIN_ID: u64 = 1;
pub const BASE_CHAIN_ID: u64 = 8453;

pub fn execution_id() -> [u8; 32] {
  let mut id = [0u8; 32];
  OsRng.fill_bytes(&mut id);
  id
}

pub fn dkg(hd_enabled: bool) -> Vec<IncompleteKeyShare<Secp256k1Curve>> {
  let id = execution_id();
  let shares = round_based::sim::run(PARTICIPANTS, |i, party| async move {
    cggmp24::keygen::<Secp256k1>(cggmp24::ExecutionId::new(&id), i, PARTICIPANTS)
      .set_threshold(THRESHOLD)
      .hd_wallet(hd_enabled)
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

pub fn generate_aux_info() -> (Vec<AuxInfo<SecurityLevel128>>, u128, u128) {
  let primes_started = std::time::Instant::now();
  let primes: Vec<_> = std::thread::scope(|scope| {
    let handles: Vec<_> = (0..PARTICIPANTS)
      .map(|_| scope.spawn(|| PregeneratedPrimes::generate(&mut OsRng)))
      .collect();
    handles
      .into_iter()
      .map(|handle| handle.join().unwrap())
      .collect()
  });
  let primes_ms = primes_started.elapsed().as_millis();

  let aux_started = std::time::Instant::now();
  let id = execution_id();
  let aux = round_based::sim::run_with_setup(primes, |i, party, primes| async move {
    cggmp24::aux_info_gen(cggmp24::ExecutionId::new(&id), i, PARTICIPANTS, primes)
      .start(&mut OsRng, party)
      .await
  })
  .unwrap()
  .expect_ok()
  .into_vec();
  let aux_ms = aux_started.elapsed().as_millis();
  (aux, primes_ms, aux_ms)
}

pub fn combine_key_shares(
  cores: Vec<IncompleteKeyShare<Secp256k1Curve>>,
  aux: Vec<AuxInfo<SecurityLevel128>>,
) -> Vec<KeyShare<Secp256k1>> {
  cores
    .into_iter()
    .zip(aux)
    .map(|parts| KeyShare::from_parts(parts).unwrap())
    .collect()
}

/// Derive a 20-byte Ethereum/Base address directly from a participant's local DKG share.
pub fn evm_address_from_public_key(public: &Point<Secp256k1Curve>) -> Address {
  let uncompressed = public.to_bytes(false);
  Address::from_raw_public_key(&uncompressed[1..])
}

pub fn derive_hd_public_key(
  share: &KeyShare<Secp256k1>,
  path: &[u32],
) -> NonZero<Point<Secp256k1Curve>> {
  let epub = share
    .extended_public_key()
    .expect("HD wallet must be enabled on this share");
  let indices: Vec<NonHardenedIndex> = path.iter().map(|&idx| idx.try_into().unwrap()).collect();
  NonZero::from_point(Slip10::derive_child_public_key_with_path(&epub, indices).public_key).unwrap()
}

pub fn transfer(chain_id: u64, nonce: u64) -> TxEip1559 {
  TxEip1559 {
    chain_id,
    nonce,
    gas_limit: 21_000,
    max_fee_per_gas: 2_000_000_000,
    max_priority_fee_per_gas: 1_000_000_000,
    to: TxKind::Call(Address::from([0x11; 20])),
    value: U256::from(1_000_000_000_000_000u64),
    ..Default::default()
  }
}

pub fn data_to_sign(tx: &TxEip1559) -> DataToSign<Secp256k1> {
  let mut preimage = Vec::new();
  tx.encode_for_signing(&mut preimage);
  DataToSign::from_different_digest(Keccak256::new_with_prefix(&preimage))
}

pub fn threshold_sign_cggmp(
  shares: &[KeyShare<Secp256k1>],
  tx: &TxEip1559,
  derivation_path: Option<&[u32]>,
) -> cggmp24::Signature<Secp256k1> {
  let data = data_to_sign(tx);
  let id = execution_id();
  let indices: Vec<_> = shares.iter().map(|share| share.i).collect();
  let indices = &indices;
  let signature = round_based::sim::run_with_setup(shares, |i, party, key| async move {
    let mut builder = cggmp24::signing(cggmp24::ExecutionId::new(&id), i, indices, key);
    if let Some(path) = derivation_path {
      builder = builder.set_derivation_path(path.iter().copied()).unwrap();
    }
    builder.sign(&mut OsRng, party, &data).await
  })
  .unwrap()
  .expect_ok()
  .expect_eq();
  let expected_pk = match derivation_path {
    Some(path) => derive_hd_public_key(&shares[0], path),
    None => shares[0].shared_public_key(),
  };
  signature.verify(&expected_pk, &data).unwrap();
  signature
}

pub fn generate_presignatures(
  shares: &[KeyShare<Secp256k1>],
  derivation_path: Option<&[u32]>,
) -> (
  Vec<Presignature<Secp256k1>>,
  PresignaturePublicData<Secp256k1Curve>,
) {
  let id = execution_id();
  let indices: Vec<_> = shares.iter().map(|share| share.i).collect();
  let indices = &indices;
  let output = round_based::sim::run_with_setup(shares, |i, party, key| async move {
    let mut builder = cggmp24::signing(cggmp24::ExecutionId::new(&id), i, indices, key);
    if let Some(path) = derivation_path {
      builder = builder.set_derivation_path(path.iter().copied()).unwrap();
    }
    builder.generate_presignature(&mut OsRng, party).await
  })
  .unwrap()
  .expect_ok()
  .into_vec();
  let (presignatures, public_data): (Vec<_>, Vec<_>) = output.into_iter().unzip();
  let commitments = public_data.first().unwrap().clone();
  assert!(public_data.iter().all(|item| item == &commitments));
  (presignatures, commitments)
}

pub fn evm_signature_for_account(
  account: Address,
  tx: &TxEip1559,
  signature: &cggmp24::Signature<Secp256k1>,
) -> Signature {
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
    .expect("threshold signature must recover expected EVM account")
}

/// Verify an EIP-1559 signed envelope through both Alloy's EIP-2718 decoder/recovery
/// and independent `k256` ECDSA verification, plus EIP-2 low-s canonicality.
pub fn verify_eip1559_envelope(
  tx: &TxEip1559,
  signature: Signature,
  expected_account: Address,
  expected_public: &Point<Secp256k1Curve>,
) -> Vec<u8> {
  let envelope: TxEnvelope = tx.clone().into_signed(signature).into();
  let encoded = envelope.encoded_2718();
  let decoded = TxEnvelope::decode_2718_exact(&encoded).unwrap();
  assert_eq!(decoded, envelope);
  assert_eq!(decoded.recover_signer().unwrap(), expected_account);

  // Independent k256 ECDSA verification and EIP-2 low-s check.
  let vk = k256::ecdsa::VerifyingKey::from_sec1_bytes(&expected_public.to_bytes(false)).unwrap();
  let mut rs = [0u8; 64];
  rs[..32].copy_from_slice(signature.r().to_be_bytes::<32>().as_slice());
  rs[32..].copy_from_slice(signature.s().to_be_bytes::<32>().as_slice());
  let k256_sig = k256::ecdsa::Signature::from_slice(&rs).unwrap();
  assert!(
    k256_sig.normalize_s().is_none(),
    "EIP-2 requires canonical low-s signatures"
  );
  use k256::ecdsa::signature::hazmat::PrehashVerifier;
  vk.verify_prehash(tx.signature_hash().as_slice(), &k256_sig)
    .unwrap();
  encoded
}

#[derive(Clone, Copy)]
pub enum CggmpKeygenAttack {
  /// Malicious coordinator flips one bit in Party 0's Round 1 broadcast commitment
  /// only on the delivery to Party 2 (equivocation).
  EquivocateRound1Broadcast { enforce_reliable_broadcast: bool },
  /// Malicious coordinator perturbs Party 0's Round 2 unicast Feldman VSS share to Party 1.
  TamperRound2UnicastShare,
}

type KeygenMsg = cggmp24_keygen::msg::threshold::Msg<Secp256k1>;

/// Drive CGGMP24 threshold keygen through an explicit malicious-coordinator message router
/// using `round_based::state_machine::wrap_protocol`. Returns each party's outcome.
pub fn run_keygen_under_malicious_coordinator(
  attack: CggmpKeygenAttack,
) -> Vec<Option<Result<IncompleteKeyShare<Secp256k1Curve>, cggmp24::keygen::KeygenError>>> {
  let id = execution_id();
  let enforce_rb = match attack {
    CggmpKeygenAttack::EquivocateRound1Broadcast {
      enforce_reliable_broadcast,
    } => enforce_reliable_broadcast,
    CggmpKeygenAttack::TamperRound2UnicastShare => true,
  };

  let mut machines: Vec<_> = (0..PARTICIPANTS)
    .map(|i| {
      round_based::state_machine::wrap_protocol(move |party| async move {
        cggmp24::keygen::<Secp256k1>(cggmp24::ExecutionId::new(&id), i, PARTICIPANTS)
          .set_threshold(THRESHOLD)
          .enforce_reliable_broadcast(enforce_rb)
          .start(&mut OsRng, party)
          .await
      })
    })
    .collect();

  let mut inboxes: Vec<VecDeque<Incoming<KeygenMsg>>> =
    (0..PARTICIPANTS).map(|_| VecDeque::new()).collect();
  let mut outputs: Vec<
    Option<Result<IncompleteKeyShare<Secp256k1Curve>, cggmp24::keygen::KeygenError>>,
  > = (0..PARTICIPANTS).map(|_| None).collect();
  let mut next_msg_id: u64 = 1;
  let mut equivocated = false;
  let mut tampered = false;

  for _step in 0..10_000 {
    let mut progressed = false;
    for i in 0..usize::from(PARTICIPANTS) {
      if outputs[i].is_some() {
        continue;
      }
      match machines[i].proceed() {
        ProceedResult::SendMsg(outgoing) => {
          progressed = true;
          let sender = i as PartyIndex;
          match outgoing.recipient {
            MessageDestination::AllParties => {
              for dest in 0..PARTICIPANTS {
                if dest == sender {
                  continue;
                }
                let mut msg = outgoing.msg.clone();
                if matches!(attack, CggmpKeygenAttack::EquivocateRound1Broadcast { .. })
                  && sender == DEVICE
                  && dest == RECOVERY
                  && !equivocated
                {
                  if let cggmp24_keygen::msg::threshold::Msg::Round1(ref mut r1) = msg {
                    r1.commitment[0] ^= 0x01;
                    equivocated = true;
                  }
                }
                inboxes[usize::from(dest)].push_back(Incoming {
                  id: next_msg_id,
                  sender,
                  msg_type: MessageType::Broadcast,
                  msg,
                });
                next_msg_id += 1;
              }
            }
            MessageDestination::OneParty(dest) => {
              let mut msg = outgoing.msg;
              if matches!(attack, CggmpKeygenAttack::TamperRound2UnicastShare)
                && sender == DEVICE
                && dest == SERVICE
                && !tampered
              {
                if let cggmp24_keygen::msg::threshold::Msg::Round2Uni(ref mut uni) = msg {
                  uni.sigma += Scalar::one();
                  tampered = true;
                }
              }
              inboxes[usize::from(dest)].push_back(Incoming {
                id: next_msg_id,
                sender,
                msg_type: MessageType::P2P,
                msg,
              });
              next_msg_id += 1;
            }
          }
        }
        ProceedResult::NeedsOneMoreMessage => {
          if let Some(msg) = inboxes[i].pop_front() {
            progressed = true;
            machines[i]
              .received_msg(msg)
              .map_err(|_| "state machine rejected message")
              .unwrap();
          }
        }
        ProceedResult::Yielded => {
          progressed = true;
        }
        ProceedResult::Output(result) => {
          progressed = true;
          outputs[i] = Some(result);
        }
        ProceedResult::Error(err) => panic!("state machine error: {err}"),
      }
    }
    if outputs.iter().all(Option::is_some) || !progressed {
      break;
    }
  }

  outputs
}
