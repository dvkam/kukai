use std::collections::BTreeMap;

use blake2::{
  digest::consts::{U20, U32},
  Blake2b, Digest,
};
use ed25519_dalek::{Signer, SigningKey, Verifier, VerifyingKey};
use frost_ed25519 as frost;
use rand_core::{OsRng, RngCore};
use sha2::Sha256;
use tezos_crypto_rs::{
  hash::{Ed25519Signature, HashTrait, PublicKeyEd25519},
  PublicKeySignatureVerifier, PublicKeyWithHash,
};

pub const DEVICE: u16 = 1;
pub const SERVICE: u16 = 2;
pub const RECOVERY: u16 = 3;
pub const PARTICIPANTS: u16 = 3;
pub const THRESHOLD: u16 = 2;

/// Tezos generic operation watermark prefix (`0x03`).
pub const TEZOS_GENERIC_WATERMARK: u8 = 0x03;

/// Per-participant long-term transport identity keys used to authenticate
/// broadcast and point-to-point DKG envelopes against a malicious coordinator.
pub struct TransportIdentities {
  signing: BTreeMap<frost::Identifier, SigningKey>,
  verifying: BTreeMap<frost::Identifier, VerifyingKey>,
}

impl Default for TransportIdentities {
  fn default() -> Self {
    Self::new()
  }
}

impl TransportIdentities {
  pub fn new() -> Self {
    let mut signing = BTreeMap::new();
    let mut verifying = BTreeMap::new();
    for number in 1u16..=PARTICIPANTS {
      let id: frost::Identifier = number.try_into().unwrap();
      let mut seed = [0u8; 32];
      OsRng.fill_bytes(&mut seed);
      let sk = SigningKey::from_bytes(&seed);
      let vk = sk.verifying_key();
      signing.insert(id, sk);
      verifying.insert(id, vk);
    }
    Self { signing, verifying }
  }

  fn sign_envelope(
    &self,
    session_id: &[u8; 32],
    round: u8,
    sender: frost::Identifier,
    recipient: Option<frost::Identifier>,
    payload: &[u8],
  ) -> AuthenticatedEnvelope {
    let preimage = envelope_preimage(session_id, round, sender, recipient, payload);
    let sig = self.signing[&sender].sign(&preimage);
    AuthenticatedEnvelope {
      sender,
      payload: payload.to_vec(),
      signature: sig.to_bytes(),
    }
  }

  fn verify_envelope(
    &self,
    session_id: &[u8; 32],
    round: u8,
    expected_sender: frost::Identifier,
    recipient: Option<frost::Identifier>,
    envelope: &AuthenticatedEnvelope,
  ) -> Result<(), CoordinatorAttackError> {
    // A valid signature by the wrong party is not enough: a coordinator can reflect a
    // recipient's own envelope back to it in place of a peer's.
    if envelope.sender != expected_sender {
      return Err(CoordinatorAttackError::SenderMismatch);
    }
    let vk = self
      .verifying
      .get(&envelope.sender)
      .ok_or(CoordinatorAttackError::UnknownSender)?;
    let preimage = envelope_preimage(
      session_id,
      round,
      envelope.sender,
      recipient,
      &envelope.payload,
    );
    let sig = ed25519_dalek::Signature::from_bytes(&envelope.signature);
    vk.verify(&preimage, &sig)
      .map_err(|_| CoordinatorAttackError::InvalidTransportSignature)
  }
}

fn envelope_preimage(
  session_id: &[u8; 32],
  round: u8,
  sender: frost::Identifier,
  recipient: Option<frost::Identifier>,
  payload: &[u8],
) -> Vec<u8> {
  let mut out = Vec::with_capacity(64 + payload.len());
  out.extend_from_slice(b"kukai-p3-01-frost-envelope-v1");
  out.extend_from_slice(session_id);
  out.push(round);
  out.extend_from_slice(&sender.serialize());
  match recipient {
    Some(r) => {
      out.push(1);
      out.extend_from_slice(&r.serialize());
    }
    None => out.push(0),
  }
  out.extend_from_slice(payload);
  out
}

#[derive(Clone)]
pub struct AuthenticatedEnvelope {
  pub sender: frost::Identifier,
  pub payload: Vec<u8>,
  pub signature: [u8; 64],
}

#[derive(Debug, PartialEq, Eq)]
pub enum CoordinatorAttackError {
  UnknownSender,
  SenderMismatch,
  InvalidTransportSignature,
  BroadcastEquivocationDetected,
  TranscriptPublicKeyMismatch,
  Frost(frost::Error),
}

impl From<frost::Error> for CoordinatorAttackError {
  fn from(value: frost::Error) -> Self {
    Self::Frost(value)
  }
}

#[derive(Clone, Copy)]
pub enum DkgAttack {
  None,
  /// Coordinator sends a fresh, distinct valid Round 1 package from Party 2 to Party 3
  /// while Party 1 receives Party 2's real Round 1 package (equivocation).
  EquivocateRound1 {
    enforce_echo_broadcast: bool,
  },
  /// Same equivocation, but the coordinator answers each participant's echo round with that
  /// participant's own signed echo.
  EquivocateRound1ReflectingEcho,
  /// Coordinator forges a Round 1 package claiming to be from Party 2 using an attacker key.
  SpoofRound1Sender,
  /// Coordinator modifies Party 2's Round 2 secret share delivered to Party 1.
  TamperRound2Share,
}

pub struct Group {
  pub shares: BTreeMap<frost::Identifier, frost::keys::KeyPackage>,
  pub public: frost::keys::PublicKeyPackage,
  pub transcript_hash: [u8; 32],
}

pub type SignatureShares = BTreeMap<frost::Identifier, frost::round2::SignatureShare>;

pub fn dkg() -> Group {
  dkg_with_coordinator(DkgAttack::None).unwrap()
}

pub fn dkg_with_coordinator(attack: DkgAttack) -> Result<Group, CoordinatorAttackError> {
  let identities = TransportIdentities::new();
  let mut session_id = [0u8; 32];
  OsRng.fill_bytes(&mut session_id);

  let mut secrets = BTreeMap::new();
  let mut round1_envelopes = BTreeMap::new();
  for number in 1u16..=PARTICIPANTS {
    let id: frost::Identifier = number.try_into().unwrap();
    let (secret, package) = frost::keys::dkg::part1(id, PARTICIPANTS, THRESHOLD, OsRng)?;
    let bytes = package.serialize()?;
    let env = identities.sign_envelope(&session_id, 1, id, None, &bytes);
    secrets.insert(id, secret);
    round1_envelopes.insert(id, (package, env));
  }

  let p1: frost::Identifier = DEVICE.try_into().unwrap();
  let p2: frost::Identifier = SERVICE.try_into().unwrap();
  let p3: frost::Identifier = RECOVERY.try_into().unwrap();

  // Build per-recipient Round 1 views as delivered by the coordinator.
  let mut delivered_r1: BTreeMap<
    frost::Identifier,
    BTreeMap<frost::Identifier, AuthenticatedEnvelope>,
  > = BTreeMap::new();
  for recipient in [p1, p2, p3] {
    let mut view = BTreeMap::new();
    for sender in [p1, p2, p3] {
      if sender == recipient {
        continue;
      }
      view.insert(sender, round1_envelopes[&sender].1.clone());
    }
    delivered_r1.insert(recipient, view);
  }

  // Inject coordinator attacks on Round 1.
  let mut equivocated_p2_alt_secret: Option<frost::keys::dkg::round1::SecretPackage> = None;
  let enforce_echo = match attack {
    DkgAttack::EquivocateRound1 { .. } | DkgAttack::EquivocateRound1ReflectingEcho => {
      // Party 2 (compromised or coordinator-colluding) signs a SECOND distinct Round 1 package
      // and sends it only to Party 3 while Party 1 receives the original package, and later
      // sends Party 3 a consistent Round 2 share derived from `alt_secret` so Party 3's Feldman
      // VSS check succeeds with a silently split group public key unless echo-broadcast is on.
      let (alt_secret, alt_pkg) = frost::keys::dkg::part1(p2, PARTICIPANTS, THRESHOLD, OsRng)?;
      let alt_bytes = alt_pkg.serialize()?;
      let alt_env = identities.sign_envelope(&session_id, 1, p2, None, &alt_bytes);
      delivered_r1.get_mut(&p3).unwrap().insert(p2, alt_env);
      equivocated_p2_alt_secret = Some(alt_secret);
      !matches!(
        attack,
        DkgAttack::EquivocateRound1 {
          enforce_echo_broadcast: false
        }
      )
    }
    DkgAttack::SpoofRound1Sender => {
      let (_fake_secret, fake_pkg) = frost::keys::dkg::part1(p2, PARTICIPANTS, THRESHOLD, OsRng)?;
      let fake_bytes = fake_pkg.serialize()?;
      let mut attacker_seed = [0u8; 32];
      OsRng.fill_bytes(&mut attacker_seed);
      let attacker_sk = SigningKey::from_bytes(&attacker_seed);
      let preimage = envelope_preimage(&session_id, 1, p2, None, &fake_bytes);
      let forged = AuthenticatedEnvelope {
        sender: p2,
        payload: fake_bytes,
        signature: attacker_sk.sign(&preimage).to_bytes(),
      };
      delivered_r1.get_mut(&p1).unwrap().insert(p2, forged);
      true
    }
    _ => true,
  };

  // Every participant verifies transport signatures on received Round 1 envelopes
  // and computes its local Round 1 transcript hash (including its own Round 1 package).
  let mut round1_packages: BTreeMap<
    frost::Identifier,
    BTreeMap<frost::Identifier, frost::keys::dkg::round1::Package>,
  > = BTreeMap::new();
  let mut local_transcript_hashes: BTreeMap<frost::Identifier, [u8; 32]> = BTreeMap::new();

  for recipient in [p1, p2, p3] {
    let mut pkgs = BTreeMap::new();
    let mut full_view: BTreeMap<frost::Identifier, Vec<u8>> = BTreeMap::new();
    full_view.insert(recipient, round1_envelopes[&recipient].1.payload.clone());
    for (sender, env) in &delivered_r1[&recipient] {
      identities.verify_envelope(&session_id, 1, *sender, None, env)?;
      let pkg = frost::keys::dkg::round1::Package::deserialize(&env.payload)?;
      pkgs.insert(*sender, pkg);
      full_view.insert(*sender, env.payload.clone());
    }
    let mut hasher = Sha256::new();
    hasher.update(b"kukai-p3-01-frost-r1-transcript-v1");
    hasher.update(session_id);
    for (sender, payload) in &full_view {
      hasher.update(sender.serialize());
      hasher.update((payload.len() as u32).to_be_bytes());
      hasher.update(payload);
    }
    let digest: [u8; 32] = hasher.finalize().into();
    local_transcript_hashes.insert(recipient, digest);
    round1_packages.insert(recipient, pkgs);
  }

  // Echo-broadcast round: each participant signs its local Round 1 transcript hash
  // and verifies all peers observed the identical Round 1 broadcast set.
  if enforce_echo {
    let mut echo_envelopes = BTreeMap::new();
    for sender in [p1, p2, p3] {
      let env = identities.sign_envelope(
        &session_id,
        10,
        sender,
        None,
        &local_transcript_hashes[&sender],
      );
      echo_envelopes.insert(sender, env);
    }
    for recipient in [p1, p2, p3] {
      let expected = local_transcript_hashes[&recipient];
      for (sender, env) in &echo_envelopes {
        if *sender == recipient {
          continue;
        }
        let env = match attack {
          DkgAttack::EquivocateRound1ReflectingEcho => &echo_envelopes[&recipient],
          _ => env,
        };
        identities.verify_envelope(&session_id, 10, *sender, None, env)?;
        if env.payload.as_slice() != expected.as_slice() {
          return Err(CoordinatorAttackError::BroadcastEquivocationDetected);
        }
      }
    }
  }

  // Round 2: compute outgoing secret shares.
  let mut round2_secrets = BTreeMap::new();
  let mut delivered_r2: BTreeMap<
    frost::Identifier,
    BTreeMap<frost::Identifier, frost::keys::dkg::round2::Package>,
  > = BTreeMap::new();
  for (id, secret) in secrets {
    let (r2_secret, mut outgoing) = frost::keys::dkg::part2(secret, &round1_packages[&id])?;
    if id == p2 {
      if let Some(alt_secret) = equivocated_p2_alt_secret.take() {
        let (_alt_r2_secret, alt_outgoing) =
          frost::keys::dkg::part2(alt_secret, &round1_packages[&p2])?;
        outgoing.insert(p3, alt_outgoing[&p3].clone());
      }
    }
    round2_secrets.insert(id, r2_secret);
    for (recipient, package) in outgoing {
      let mut delivered_pkg = package;
      if matches!(attack, DkgAttack::TamperRound2Share) && id == p2 && recipient == p1 {
        let mut raw = delivered_pkg.serialize()?;
        let last = raw.len() - 1;
        raw[last] ^= 0x01;
        delivered_pkg = frost::keys::dkg::round2::Package::deserialize(&raw)?;
      }
      delivered_r2
        .entry(recipient)
        .or_default()
        .insert(id, delivered_pkg);
    }
  }

  // Round 3: each participant derives its own KeyPackage and PublicKeyPackage locally.
  let mut shares = BTreeMap::new();
  let mut agreed_public: Option<frost::keys::PublicKeyPackage> = None;
  for (id, secret) in round2_secrets {
    let (key, public) =
      frost::keys::dkg::part3(&secret, &round1_packages[&id], &delivered_r2[&id])?;
    if let Some(prev) = &agreed_public {
      if prev != &public {
        return Err(CoordinatorAttackError::TranscriptPublicKeyMismatch);
      }
    } else {
      agreed_public = Some(public);
    }
    shares.insert(id, key);
  }

  Ok(Group {
    shares,
    public: agreed_public.unwrap(),
    transcript_hash: local_transcript_hashes[&p1],
  })
}

pub fn sign(
  shares: &BTreeMap<frost::Identifier, frost::keys::KeyPackage>,
  public: &frost::keys::PublicKeyPackage,
  message: &[u8],
) -> Result<frost::Signature, frost::Error> {
  let (package, sig_shares) = signature_shares(shares, message)?;
  frost::aggregate(&package, &sig_shares, public)
}

pub fn signature_shares(
  shares: &BTreeMap<frost::Identifier, frost::keys::KeyPackage>,
  message: &[u8],
) -> Result<(frost::SigningPackage, SignatureShares), frost::Error> {
  let mut nonces = BTreeMap::new();
  let mut commitments = BTreeMap::new();
  for (id, key) in shares {
    let (nonce, commitment) = frost::round1::commit(key.signing_share(), &mut OsRng);
    nonces.insert(*id, nonce);
    commitments.insert(*id, commitment);
  }
  let package = frost::SigningPackage::new(commitments, message);
  let mut sig_shares = BTreeMap::new();
  for (id, nonce) in nonces {
    sig_shares.insert(id, frost::round2::sign(&package, &nonce, &shares[&id])?);
  }
  Ok((package, sig_shares))
}

/// Derive a Solana Base58 address directly from a participant's local DKG verifying key.
pub fn solana_address_from_key_package(key: &frost::keys::KeyPackage) -> String {
  let pubkey = key.verifying_key().serialize().unwrap();
  bs58::encode(pubkey).into_string()
}

/// Construct a representative Solana legacy SystemProgram::Transfer transaction message.
/// Wire format per Solana legacy message specification:
///   header (3 bytes: num_required_signatures=1, num_readonly_signed=0, num_readonly_unsigned=1)
///   compact-u16 account count (3) + [payer, recipient, system_program (32 zero bytes)]
///   recent_blockhash (32 bytes)
///   compact-u16 instruction count (1)
///   instruction: program_id_index=2, accounts=[0, 1], data=(u32 LE opcode 2 || u64 LE lamports)
pub fn solana_transfer_message(
  payer_pubkey: &[u8; 32],
  recipient_pubkey: &[u8; 32],
  recent_blockhash: &[u8; 32],
  lamports: u64,
) -> Vec<u8> {
  let mut msg = Vec::with_capacity(160);
  // Header
  msg.extend_from_slice(&[1, 0, 1]);
  // 3 account keys
  msg.push(3);
  msg.extend_from_slice(payer_pubkey);
  msg.extend_from_slice(recipient_pubkey);
  msg.extend_from_slice(&[0u8; 32]); // System Program ID 11111111111111111111111111111111
                                     // Recent blockhash
  msg.extend_from_slice(recent_blockhash);
  // 1 instruction
  msg.push(1);
  msg.push(2); // program_id_index = System Program
  msg.push(2); // 2 account indices
  msg.push(0); // payer
  msg.push(1); // recipient
  msg.push(12); // data length = 4 + 8
  msg.extend_from_slice(&2u32.to_le_bytes()); // SystemInstruction::Transfer = 2
  msg.extend_from_slice(&lamports.to_le_bytes());
  msg
}

pub fn verify_solana_signature(pubkey: &[u8; 32], message: &[u8], sig_bytes: &[u8; 64]) -> bool {
  solana_signature::Signature::from(*sig_bytes).verify(pubkey, message)
}

/// Derive a Tezos `tz1...` Base58Check address and 20-byte PKH directly from a local DKG key.
pub fn tezos_tz1_from_key_package(key: &frost::keys::KeyPackage) -> ([u8; 20], String) {
  let pubkey = key.verifying_key().serialize().unwrap();
  let pkh_bytes: [u8; 20] = Blake2b::<U20>::digest(&pubkey).into();
  // Cross-check against tezos_crypto_rs's own PKH derivation.
  let pk = PublicKeyEd25519::try_from_bytes(&pubkey).unwrap();
  let tz1 = pk.pk_hash().to_base58_check();
  assert_eq!(pk.pk_hash().as_ref(), &pkh_bytes);
  (pkh_bytes, tz1)
}

pub fn tezos_digest(watermarked: &[u8]) -> [u8; 32] {
  Blake2b::<U32>::digest(watermarked).into()
}

fn encode_zarith(mut value: u64, out: &mut Vec<u8>) {
  loop {
    let mut byte = (value & 0x7f) as u8;
    value >>= 7;
    if value != 0 {
      byte |= 0x80;
    }
    out.push(byte);
    if value == 0 {
      break;
    }
  }
}

#[derive(Clone, Copy)]
pub struct TezosTransferParams {
  pub branch: [u8; 32],
  pub source_tz1_pkh: [u8; 20],
  pub destination_tz1_pkh: [u8; 20],
  pub fee_mutez: u64,
  pub counter: u64,
  pub gas_limit: u64,
  pub storage_limit: u64,
  pub amount_mutez: u64,
}

/// Construct a representative Tezos U025 unsigned manager transaction matching
/// `experiments/tezos-encoding/synthetic.json` (86 bytes for tz1 -> tz1 with no parameters).
pub fn tezos_unsigned_transfer(params: &TezosTransferParams) -> Vec<u8> {
  let mut op = Vec::with_capacity(86);
  op.extend_from_slice(&params.branch);
  op.push(0x6c); // manager transaction tag (108)
  op.push(0x00); // source implicit tz1 tag
  op.extend_from_slice(&params.source_tz1_pkh);
  encode_zarith(params.fee_mutez, &mut op);
  encode_zarith(params.counter, &mut op);
  encode_zarith(params.gas_limit, &mut op);
  encode_zarith(params.storage_limit, &mut op);
  encode_zarith(params.amount_mutez, &mut op);
  op.push(0x00); // implicit contract tag
  op.push(0x00); // destination tz1 tag
  op.extend_from_slice(&params.destination_tz1_pkh);
  op.push(0x00); // parameters absent
  op
}

pub fn tezos_watermarked(watermark: u8, unsigned_op: &[u8]) -> Vec<u8> {
  let mut out = Vec::with_capacity(1 + unsigned_op.len());
  out.push(watermark);
  out.extend_from_slice(unsigned_op);
  out
}

pub fn verify_tezos_signature(pubkey: &[u8; 32], watermarked: &[u8], sig_bytes: &[u8; 64]) -> bool {
  let Ok(pk) = PublicKeyEd25519::try_from_bytes(pubkey) else {
    return false;
  };
  let Ok(sig) = Ed25519Signature::try_from_bytes(sig_bytes) else {
    return false;
  };
  pk.verify_signature(&sig, watermarked).unwrap_or(false)
}
