use std::collections::BTreeMap;

use blake2::{digest::consts::U32, Blake2b, Digest};
use frost::keys::{KeyPackage, PublicKeyPackage};
use frost::round1::{SigningCommitments, SigningNonces};
use frost::round2::SignatureShare;
use frost::{Identifier, SigningPackage};
use frost_ed25519 as frost;
use rand_core::OsRng;
use tezos_crypto_rs::{
    hash::{Ed25519Signature, HashTrait, PublicKeyEd25519},
    PublicKeySignatureVerifier,
};

pub const DEVICE: u16 = 1;
pub const SERVICE: u16 = 2;
pub const RECOVERY: u16 = 3;

#[derive(Clone, Debug)]
pub struct SerializedGroup {
    pub device: Vec<u8>,
    pub service: Vec<u8>,
    pub recovery: Vec<u8>,
    pub public_key_package: Vec<u8>,
    pub verifying_key: [u8; 32],
}

#[derive(Clone, Debug)]
pub struct TwoPhaseRound1 {
    pub id_a: u16,
    pub id_b: u16,
    pub nonces_a: Vec<u8>,
    pub nonces_b: Vec<u8>,
    pub signing_package: Vec<u8>,
}

fn id(number: u16) -> Result<Identifier, String> {
    Identifier::try_from(number).map_err(|err| format!("invalid identifier {number}: {err}"))
}

pub fn tezos_digest(watermarked_message: &[u8]) -> Vec<u8> {
    Blake2b::<U32>::digest(watermarked_message).to_vec()
}

pub fn to_hex(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for &byte in bytes {
        out.push(HEX[(byte >> 4) as usize] as char);
        out.push(HEX[(byte & 0x0f) as usize] as char);
    }
    out
}

pub fn from_hex(input: &str) -> Result<Vec<u8>, String> {
    if !input.len().is_multiple_of(2) {
        return Err("hex string must have even length".to_string());
    }
    let bytes = input.as_bytes();
    let mut out = Vec::with_capacity(bytes.len() / 2);
    let (pairs, _) = bytes.as_chunks::<2>();
    for &[hi_byte, lo_byte] in pairs {
        let hi = hex_nibble(hi_byte)?;
        let lo = hex_nibble(lo_byte)?;
        out.push((hi << 4) | lo);
    }
    Ok(out)
}

fn hex_nibble(byte: u8) -> Result<u8, String> {
    match byte {
        b'0'..=b'9' => Ok(byte - b'0'),
        b'a'..=b'f' => Ok(byte - b'a' + 10),
        b'A'..=b'F' => Ok(byte - b'A' + 10),
        _ => Err(format!("invalid hex byte: {byte}")),
    }
}

fn serialize_group(
    shares: &BTreeMap<Identifier, KeyPackage>,
    public: &PublicKeyPackage,
) -> Result<SerializedGroup, String> {
    let device = shares
        .get(&id(DEVICE)?)
        .ok_or("missing device share")?
        .serialize()
        .map_err(|err| format!("serialize device share: {err}"))?;
    let service = shares
        .get(&id(SERVICE)?)
        .ok_or("missing service share")?
        .serialize()
        .map_err(|err| format!("serialize service share: {err}"))?;
    let recovery = shares
        .get(&id(RECOVERY)?)
        .ok_or("missing recovery share")?
        .serialize()
        .map_err(|err| format!("serialize recovery share: {err}"))?;
    let public_key_package = public
        .serialize()
        .map_err(|err| format!("serialize public key package: {err}"))?;
    let verifying_key_vec = public
        .verifying_key()
        .serialize()
        .map_err(|err| format!("serialize verifying key: {err}"))?;
    let verifying_key: [u8; 32] = verifying_key_vec
        .try_into()
        .map_err(|_| "verifying key must be 32 bytes".to_string())?;
    Ok(SerializedGroup {
        device,
        service,
        recovery,
        public_key_package,
        verifying_key,
    })
}

fn run_ceremony(
    old: Option<(&BTreeMap<Identifier, KeyPackage>, &PublicKeyPackage)>,
    dropped: Option<(Identifier, Identifier)>,
) -> Result<(BTreeMap<Identifier, KeyPackage>, PublicKeyPackage), String> {
    let mut secrets = BTreeMap::new();
    let mut broadcasts = BTreeMap::new();
    for number in 1u16..=3 {
        let participant = id(number)?;
        let (secret, broadcast) = match old {
            None => frost::keys::dkg::part1(participant, 3, 2, OsRng),
            Some(_) => frost::keys::refresh::refresh_dkg_part1(participant, 3, 2, OsRng),
        }
        .map_err(|err| format!("round1 failed: {err}"))?;
        secrets.insert(participant, secret);
        broadcasts.insert(participant, broadcast);
    }

    let mut round1_inputs = BTreeMap::new();
    let mut round2_secrets = BTreeMap::new();
    let mut deliveries = BTreeMap::new();
    for (participant, secret) in secrets {
        let received: BTreeMap<_, _> = broadcasts
            .iter()
            .filter(|(sender, _)| **sender != participant)
            .map(|(sender, package)| (*sender, package.clone()))
            .collect();
        let (secret, outgoing) = match old {
            None => frost::keys::dkg::part2(secret, &received),
            Some(_) => frost::keys::refresh::refresh_dkg_part2(secret, &received),
        }
        .map_err(|err| format!("round2 failed: {err}"))?;
        round1_inputs.insert(participant, received);
        round2_secrets.insert(participant, secret);
        for (recipient, package) in outgoing {
            if dropped == Some((participant, recipient)) {
                continue;
            }
            deliveries
                .entry(recipient)
                .or_insert_with(BTreeMap::new)
                .insert(participant, package);
        }
    }

    let mut shares = BTreeMap::new();
    let mut agreed_public: Option<PublicKeyPackage> = None;
    for (participant, secret) in round2_secrets {
        let received_round2 = deliveries.get(&participant).cloned().unwrap_or_default();
        let (key, public) = match old {
            None => {
                frost::keys::dkg::part3(&secret, &round1_inputs[&participant], &received_round2)
            }
            Some((old_shares, old_public)) => frost::keys::refresh::refresh_dkg_shares(
                &secret,
                &round1_inputs[&participant],
                &received_round2,
                old_public.clone(),
                old_shares[&participant].clone(),
            ),
        }
        .map_err(|err| format!("round3 failed: {err}"))?;
        if let Some(previous) = &agreed_public {
            if previous != &public {
                return Err("participants disagree on group public key".to_string());
            }
        } else {
            agreed_public = Some(public);
        }
        shares.insert(participant, key);
    }
    Ok((shares, agreed_public.ok_or("no public key produced")?))
}

pub fn dkg_serialized() -> Result<SerializedGroup, String> {
    let (shares, public) = run_ceremony(None, None)?;
    serialize_group(&shares, &public)
}

pub fn refresh_serialized(
    device_bytes: &[u8],
    service_bytes: &[u8],
    recovery_bytes: &[u8],
    public_pkg_bytes: &[u8],
    drop_delivery: bool,
) -> Result<SerializedGroup, String> {
    let device =
        KeyPackage::deserialize(device_bytes).map_err(|err| format!("device share: {err}"))?;
    let service =
        KeyPackage::deserialize(service_bytes).map_err(|err| format!("service share: {err}"))?;
    let recovery =
        KeyPackage::deserialize(recovery_bytes).map_err(|err| format!("recovery share: {err}"))?;
    let public = PublicKeyPackage::deserialize(public_pkg_bytes)
        .map_err(|err| format!("public key package: {err}"))?;
    let old_shares = BTreeMap::from([
        (id(DEVICE)?, device),
        (id(SERVICE)?, service),
        (id(RECOVERY)?, recovery),
    ]);
    let dropped = if drop_delivery {
        Some((id(DEVICE)?, id(RECOVERY)?))
    } else {
        None
    };
    let (new_shares, new_public) = run_ceremony(Some((&old_shares, &public)), dropped)?;
    serialize_group(&new_shares, &new_public)
}

pub fn repair_device_share(
    service_bytes: &[u8],
    recovery_bytes: &[u8],
    public_pkg_bytes: &[u8],
) -> Result<Vec<u8>, String> {
    use frost::keys::repairable::{repair_share_part1, repair_share_part2, repair_share_part3};

    let service_id = id(SERVICE)?;
    let recovery_id = id(RECOVERY)?;
    let device_id = id(DEVICE)?;
    let service =
        KeyPackage::deserialize(service_bytes).map_err(|err| format!("service share: {err}"))?;
    let recovery =
        KeyPackage::deserialize(recovery_bytes).map_err(|err| format!("recovery share: {err}"))?;
    let public = PublicKeyPackage::deserialize(public_pkg_bytes)
        .map_err(|err| format!("public key package: {err}"))?;

    let helpers = [service_id, recovery_id];
    let helper_shares = BTreeMap::from([(service_id, service), (recovery_id, recovery)]);
    let mut received: BTreeMap<Identifier, Vec<_>> = BTreeMap::new();
    for helper in helpers {
        let outgoing = repair_share_part1::<frost::Ed25519Sha512, _>(
            &helpers,
            &helper_shares[&helper],
            &mut OsRng,
            device_id,
        )
        .map_err(|err| format!("repair part1: {err}"))?;
        for (recipient, delta) in outgoing {
            received.entry(recipient).or_default().push(delta);
        }
    }
    let sigmas: Vec<_> = helpers
        .iter()
        .map(|helper| repair_share_part2(&received[helper]))
        .collect();
    let repaired = repair_share_part3(&sigmas, device_id, &public)
        .map_err(|err| format!("repair part3: {err}"))?;
    repaired
        .serialize()
        .map_err(|err| format!("serialize repaired device share: {err}"))
}

pub fn round1_commit_pair(
    share_a_bytes: &[u8],
    share_b_bytes: &[u8],
    message: &[u8],
) -> Result<TwoPhaseRound1, String> {
    let share_a =
        KeyPackage::deserialize(share_a_bytes).map_err(|err| format!("share_a: {err}"))?;
    let share_b =
        KeyPackage::deserialize(share_b_bytes).map_err(|err| format!("share_b: {err}"))?;
    if share_a.identifier() == share_b.identifier() {
        return Err("signing pair must have distinct participant identifiers".to_string());
    }
    let (nonces_a, commit_a) = frost::round1::commit(share_a.signing_share(), &mut OsRng);
    let (nonces_b, commit_b) = frost::round1::commit(share_b.signing_share(), &mut OsRng);
    let commitments = BTreeMap::from([
        (*share_a.identifier(), commit_a),
        (*share_b.identifier(), commit_b),
    ]);
    let package = SigningPackage::new(commitments, message);
    Ok(TwoPhaseRound1 {
        id_a: identifier_to_u16(*share_a.identifier())?,
        id_b: identifier_to_u16(*share_b.identifier())?,
        nonces_a: nonces_a
            .serialize()
            .map_err(|err| format!("serialize nonces_a: {err}"))?,
        nonces_b: nonces_b
            .serialize()
            .map_err(|err| format!("serialize nonces_b: {err}"))?,
        signing_package: package
            .serialize()
            .map_err(|err| format!("serialize signing package: {err}"))?,
    })
}

/// One participant's Round-1 output as `(nonces, commitments)`. The nonces stay with that participant.
pub fn round1_commit_single(share_bytes: &[u8]) -> Result<(Vec<u8>, Vec<u8>), String> {
    let share = KeyPackage::deserialize(share_bytes).map_err(|err| format!("share: {err}"))?;
    let (nonces, commitments) = frost::round1::commit(share.signing_share(), &mut OsRng);
    Ok((
        nonces
            .serialize()
            .map_err(|err| format!("serialize nonces: {err}"))?,
        commitments
            .serialize()
            .map_err(|err| format!("serialize commitments: {err}"))?,
    ))
}

/// Build the Device + Service signing package for `message`.
pub fn build_signing_package(
    device_commitments: &[u8],
    service_commitments: &[u8],
    message: &[u8],
) -> Result<Vec<u8>, String> {
    let device = SigningCommitments::deserialize(device_commitments)
        .map_err(|err| format!("device commitments: {err}"))?;
    let service = SigningCommitments::deserialize(service_commitments)
        .map_err(|err| format!("service commitments: {err}"))?;
    SigningPackage::new(
        BTreeMap::from([(id(DEVICE)?, device), (id(SERVICE)?, service)]),
        message,
    )
    .serialize()
    .map_err(|err| format!("serialize signing package: {err}"))
}

fn identifier_to_u16(identifier: Identifier) -> Result<u16, String> {
    for candidate in [DEVICE, SERVICE, RECOVERY] {
        if id(candidate)? == identifier {
            return Ok(candidate);
        }
    }
    Err("unknown participant identifier".to_string())
}

pub fn round2_sign_single(
    share_bytes: &[u8],
    nonces_bytes: &[u8],
    signing_package_bytes: &[u8],
) -> Result<Vec<u8>, String> {
    let share = KeyPackage::deserialize(share_bytes).map_err(|err| format!("share: {err}"))?;
    let nonces =
        SigningNonces::deserialize(nonces_bytes).map_err(|err| format!("nonces: {err}"))?;
    let package = SigningPackage::deserialize(signing_package_bytes)
        .map_err(|err| format!("signing package: {err}"))?;
    let sig_share = frost::round2::sign(&package, &nonces, &share)
        .map_err(|err| format!("round2 sign: {err}"))?;
    Ok(sig_share.serialize())
}

pub fn aggregate_two_signature_shares(
    id_a: u16,
    sig_share_a_bytes: &[u8],
    id_b: u16,
    sig_share_b_bytes: &[u8],
    signing_package_bytes: &[u8],
    public_pkg_bytes: &[u8],
) -> Result<[u8; 64], String> {
    let share_a = SignatureShare::deserialize(sig_share_a_bytes)
        .map_err(|err| format!("sig_share_a: {err}"))?;
    let share_b = SignatureShare::deserialize(sig_share_b_bytes)
        .map_err(|err| format!("sig_share_b: {err}"))?;
    let package = SigningPackage::deserialize(signing_package_bytes)
        .map_err(|err| format!("signing package: {err}"))?;
    let public = PublicKeyPackage::deserialize(public_pkg_bytes)
        .map_err(|err| format!("public key package: {err}"))?;
    let shares = BTreeMap::from([(id(id_a)?, share_a), (id(id_b)?, share_b)]);
    let signature =
        frost::aggregate(&package, &shares, &public).map_err(|err| format!("aggregate: {err}"))?;
    let serialized = signature
        .serialize()
        .map_err(|err| format!("serialize signature: {err}"))?;
    serialized
        .try_into()
        .map_err(|_| "signature must be 64 bytes".to_string())
}

pub fn sign_two_shares(
    share_a_bytes: &[u8],
    share_b_bytes: &[u8],
    public_pkg_bytes: &[u8],
    message: &[u8],
) -> Result<[u8; 64], String> {
    let r1 = round1_commit_pair(share_a_bytes, share_b_bytes, message)?;
    let sig_a = round2_sign_single(share_a_bytes, &r1.nonces_a, &r1.signing_package)?;
    let sig_b = round2_sign_single(share_b_bytes, &r1.nonces_b, &r1.signing_package)?;
    aggregate_two_signature_shares(
        r1.id_a,
        &sig_a,
        r1.id_b,
        &sig_b,
        &r1.signing_package,
        public_pkg_bytes,
    )
}

pub fn sign_single_share_must_fail(
    share_bytes: &[u8],
    public_pkg_bytes: &[u8],
    message: &[u8],
) -> Result<[u8; 64], String> {
    let share = KeyPackage::deserialize(share_bytes).map_err(|err| format!("share: {err}"))?;
    let public = PublicKeyPackage::deserialize(public_pkg_bytes)
        .map_err(|err| format!("public key package: {err}"))?;
    let (nonces, commitment) = frost::round1::commit(share.signing_share(), &mut OsRng);
    let commitments = BTreeMap::from([(*share.identifier(), commitment)]);
    let package = SigningPackage::new(commitments, message);
    let sig_share = frost::round2::sign(&package, &nonces, &share)
        .map_err(|err| format!("round2 sign: {err}"))?;
    let shares = BTreeMap::from([(*share.identifier(), sig_share)]);
    let signature =
        frost::aggregate(&package, &shares, &public).map_err(|err| format!("aggregate: {err}"))?;
    let serialized = signature
        .serialize()
        .map_err(|err| format!("serialize signature: {err}"))?;
    serialized
        .try_into()
        .map_err(|_| "signature must be 64 bytes".to_string())
}

pub fn verify_solana_signature(public_key: &[u8], message: &[u8], signature: &[u8]) -> bool {
    let Ok(sig_bytes) = <[u8; 64]>::try_from(signature) else {
        return false;
    };
    solana_signature::Signature::from(sig_bytes).verify(public_key, message)
}

pub fn verify_tezos_signature(
    public_key: &[u8],
    watermarked_message: &[u8],
    signature: &[u8],
) -> bool {
    let Ok(sig) = Ed25519Signature::try_from_bytes(signature) else {
        return false;
    };
    let Ok(key) = PublicKeyEd25519::try_from_bytes(public_key) else {
        return false;
    };
    key.verify_signature(&sig, watermarked_message)
        .unwrap_or(false)
}

#[cfg(target_arch = "wasm32")]
mod wasm;
