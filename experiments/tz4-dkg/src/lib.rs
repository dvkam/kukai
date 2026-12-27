use std::collections::BTreeMap;
use std::num::NonZeroU32;

use blake2::digest::{Update, VariableOutput};
use blake2::Blake2bVar;
use blst::{min_pk, BLST_ERROR};
use commonware_codec::Encode;
use commonware_cryptography::bls12381::dkg::feldman_desmedt::{
    Dealer, DealerPrivMsg, DealerPubMsg, Info, Logs, Output, Player, Reveal,
};
use commonware_cryptography::bls12381::primitives::group::{
    Share, G2_MESSAGE, G2_PROOF_OF_POSSESSION,
};
use commonware_cryptography::bls12381::primitives::ops::{self, threshold};
use commonware_cryptography::bls12381::primitives::sharing::{Mode, Sharing};
use commonware_cryptography::bls12381::primitives::variant::{MinPk, PartialSignature};
use commonware_cryptography::ed25519::{PrivateKey, PublicKey};
use commonware_cryptography::Signer;
use commonware_parallel::Sequential;
use commonware_utils::ordered::Set;
use commonware_utils::Faults;
use rand_chacha::ChaCha20Rng;

pub const DKG_NAMESPACE: &[u8] = b"kukai-tz4-dkg-screen-v1";
pub const TEZOS_SIGN_DST: &[u8] = b"BLS_SIG_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_";
pub const TEZOS_POP_DST: &[u8] = b"BLS_POP_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_";
pub const GENERIC_WATERMARK: u8 = 0x03;

const TZ4_PREFIX: [u8; 3] = [6, 161, 166];
const BLPK_PREFIX: [u8; 4] = [6, 149, 135, 204];
const BLSIG_PREFIX: [u8; 4] = [40, 171, 64, 207];

/// Honest-majority fault model (`n = 2f + 1`): for `n = 3`, `max_faults = 1` and `quorum = 2`.
///
/// `commonware-utils`'s built-in `N3f1` model yields quorum 3 for `n = 3` (`3 - floor(2/3) = 3`),
/// so a 2-of-3 wallet committee uses `N2f1`.
#[derive(Clone, Copy, Debug)]
pub struct N2f1;

impl Faults for N2f1 {
    fn max_faults(n: NonZeroU32) -> u32 {
        (n.get() - 1) / 2
    }
}

pub struct DkgCommitteeResult {
    pub output: Output<MinPk, PublicKey>,
    pub shares: BTreeMap<PublicKey, Share>,
    pub group_pk: [u8; 48],
}

pub fn group_public_key_bytes(sharing: &Sharing<MinPk>) -> Result<[u8; 48], String> {
    sharing
        .public()
        .encode()
        .as_ref()
        .try_into()
        .map_err(|_| "encoded MinPk public key was not 48 bytes".to_string())
}

pub fn run_feldman_desmedt_dkg(
    rng: &mut ChaCha20Rng,
    round: u64,
    participants: &[PrivateKey],
) -> Result<DkgCommitteeResult, String> {
    run_feldman_desmedt_round(
        rng,
        round,
        None,
        participants,
        &BTreeMap::new(),
        participants,
    )
}

pub fn run_feldman_desmedt_reshare(
    rng: &mut ChaCha20Rng,
    round: u64,
    previous: Output<MinPk, PublicKey>,
    dealers: &[PrivateKey],
    previous_shares: &BTreeMap<PublicKey, Share>,
    new_players: &[PrivateKey],
) -> Result<DkgCommitteeResult, String> {
    run_feldman_desmedt_round(
        rng,
        round,
        Some(previous),
        dealers,
        previous_shares,
        new_players,
    )
}

fn run_feldman_desmedt_round(
    rng: &mut ChaCha20Rng,
    round: u64,
    previous: Option<Output<MinPk, PublicKey>>,
    dealers: &[PrivateKey],
    previous_shares: &BTreeMap<PublicKey, Share>,
    players: &[PrivateKey],
) -> Result<DkgCommitteeResult, String> {
    let dealer_set = Set::try_from(dealers.iter().map(Signer::public_key).collect::<Vec<_>>())
        .map_err(|e| format!("duplicate dealer public key: {e:?}"))?;
    let player_set = Set::try_from(players.iter().map(Signer::public_key).collect::<Vec<_>>())
        .map_err(|e| format!("duplicate player public key: {e:?}"))?;

    let info = Info::<MinPk, PublicKey>::new::<N2f1>(
        DKG_NAMESPACE,
        round,
        previous,
        Mode::NonZeroCounter,
        Reveal::V1,
        dealer_set,
        player_set,
    )
    .map_err(|e| format!("Info::new failed: {e:?}"))?;

    let mut dealer_states = BTreeMap::new();
    let mut delivered: BTreeMap<PublicKey, Vec<(PublicKey, DealerPubMsg<MinPk>, DealerPrivMsg)>> =
        BTreeMap::new();

    for dealer_sk in dealers {
        let dealer_pk = dealer_sk.public_key();
        let prev_share = previous_shares.get(&dealer_pk).cloned();
        let (dealer, pub_msg, priv_msgs) = Dealer::<MinPk, PrivateKey>::start::<N2f1>(
            &mut *rng,
            info.clone(),
            dealer_sk.clone(),
            prev_share,
        )
        .map_err(|e| format!("Dealer::start failed: {e:?}"))?;
        for (player_pk, priv_msg) in priv_msgs {
            delivered.entry(player_pk).or_default().push((
                dealer_pk.clone(),
                pub_msg.clone(),
                priv_msg,
            ));
        }
        dealer_states.insert(dealer_pk, dealer);
    }

    let mut player_states = BTreeMap::new();
    for player_sk in players {
        let player_pk = player_sk.public_key();
        let mut player = Player::<MinPk, PrivateKey>::new(info.clone(), player_sk.clone())
            .map_err(|e| format!("Player::new failed: {e:?}"))?;
        for (dealer_pk, pub_msg, priv_msg) in delivered.remove(&player_pk).unwrap_or_default() {
            let ack = player
                .dealer_message::<N2f1>(dealer_pk.clone(), pub_msg, priv_msg)
                .map_err(|e| format!("Player::dealer_message failed: {e:?}"))?
                .ok_or_else(|| "duplicate dealer message".to_string())?;
            dealer_states
                .get_mut(&dealer_pk)
                .ok_or_else(|| "missing dealer state".to_string())?
                .receive_player_ack(player_pk.clone(), ack)
                .map_err(|e| format!("Dealer::receive_player_ack failed: {e:?}"))?;
        }
        player_states.insert(player_pk, player);
    }

    let mut logs = Logs::<MinPk, PublicKey, N2f1>::new(info.clone());
    for (_, dealer) in dealer_states {
        let signed_log = dealer.finalize::<N2f1>();
        let (dealer_pk, verified_log) = signed_log
            .check(&info)
            .ok_or_else(|| "SignedDealerLog::check failed".to_string())?;
        logs.record(dealer_pk, verified_log);
    }

    let mut shares = BTreeMap::new();
    let mut agreed_output: Option<Output<MinPk, PublicKey>> = None;
    for (player_pk, player) in player_states {
        let (output, share) = player
            .finalize::<N2f1>(&mut *rng, logs.clone(), &Sequential)
            .map_err(|e| format!("Player::finalize failed: {e:?}"))?;
        match &agreed_output {
            Some(existing) if existing.public() != output.public() => {
                return Err("players disagreed on public sharing output".to_string());
            }
            None => agreed_output = Some(output),
            Some(_) => {}
        }
        shares.insert(player_pk, share);
    }

    let output = agreed_output.ok_or_else(|| "no players finalized".to_string())?;
    let group_pk = group_public_key_bytes(output.public())?;
    Ok(DkgCommitteeResult {
        output,
        shares,
        group_pk,
    })
}

pub fn partial_sign_pop(share: &Share, group_pk: &[u8; 48]) -> PartialSignature<MinPk> {
    PartialSignature::<MinPk> {
        index: share.index,
        value: ops::sign::<MinPk>(&share.private, G2_PROOF_OF_POSSESSION, group_pk),
    }
}

pub fn partial_sign_operation(share: &Share, watermarked_op: &[u8]) -> PartialSignature<MinPk> {
    PartialSignature::<MinPk> {
        index: share.index,
        value: ops::sign::<MinPk>(&share.private, G2_MESSAGE, watermarked_op),
    }
}

pub fn recover_signature<'a>(
    sharing: &Sharing<MinPk>,
    partials: impl IntoIterator<Item = &'a PartialSignature<MinPk>>,
) -> Result<[u8; 96], String> {
    let sig = threshold::recover::<MinPk, _>(sharing, partials, &Sequential)
        .map_err(|e| format!("threshold::recover failed: {e:?}"))?;
    sig.encode()
        .as_ref()
        .try_into()
        .map_err(|_| "encoded MinPk signature was not 96 bytes".to_string())
}

// --- Tezos U025 tz4 encoding and independent blst 0.3.17 verification helpers ---

fn b58check(prefix: &[u8], payload: &[u8]) -> String {
    let mut raw = Vec::with_capacity(prefix.len() + payload.len());
    raw.extend_from_slice(prefix);
    raw.extend_from_slice(payload);
    bs58::encode(raw).with_check().into_string()
}

pub fn pkh_from_blpk(pk_bytes: &[u8; 48]) -> [u8; 20] {
    let mut hasher = Blake2bVar::new(20).expect("valid 20-byte blake2b output");
    hasher.update(pk_bytes);
    let mut out = [0u8; 20];
    hasher.finalize_variable(&mut out).expect("20-byte hash");
    out
}

pub fn blake2b_256(data: &[u8]) -> [u8; 32] {
    let mut hasher = Blake2bVar::new(32).expect("valid 32-byte blake2b output");
    hasher.update(data);
    let mut out = [0u8; 32];
    hasher.finalize_variable(&mut out).expect("32-byte hash");
    out
}

pub fn encode_tz4(pkh: &[u8; 20]) -> String {
    b58check(&TZ4_PREFIX, pkh)
}

pub fn encode_blpk(pk_bytes: &[u8; 48]) -> String {
    b58check(&BLPK_PREFIX, pk_bytes)
}

pub fn encode_blsig(sig_bytes: &[u8; 96]) -> String {
    b58check(&BLSIG_PREFIX, sig_bytes)
}

pub fn watermark_operation(unsigned: &[u8], watermark: u8) -> Vec<u8> {
    let mut out = Vec::with_capacity(1 + unsigned.len());
    out.push(watermark);
    out.extend_from_slice(unsigned);
    out
}

pub fn verify_with_dst(
    pk_bytes: &[u8; 48],
    message: &[u8],
    dst: &[u8],
    sig_bytes: &[u8; 96],
) -> bool {
    let Ok(pk) = min_pk::PublicKey::key_validate(pk_bytes) else {
        return false;
    };
    let Ok(sig) = min_pk::Signature::sig_validate(sig_bytes, true) else {
        return false;
    };
    sig.verify(true, message, dst, &[], &pk, true) == BLST_ERROR::BLST_SUCCESS
}

pub fn verify_pop(pk_bytes: &[u8; 48], proof_bytes: &[u8; 96]) -> bool {
    verify_with_dst(pk_bytes, pk_bytes, TEZOS_POP_DST, proof_bytes)
}

pub fn verify_operation_signature(
    pk_bytes: &[u8; 48],
    watermarked: &[u8],
    sig_bytes: &[u8; 96],
) -> bool {
    verify_with_dst(pk_bytes, watermarked, TEZOS_SIGN_DST, sig_bytes)
}

pub fn forge_tz4_reveal_with_proof(
    branch: [u8; 32],
    source_pkh: [u8; 20],
    compressed_pk: [u8; 48],
    proof: [u8; 96],
) -> Vec<u8> {
    let mut unsigned = Vec::with_capacity(210);
    unsigned.extend_from_slice(&branch);
    unsigned.extend_from_slice(&[107, 3]);
    unsigned.extend_from_slice(&source_pkh);
    unsigned.extend_from_slice(&[0xf4, 0x03]);
    unsigned.push(1);
    unsigned.extend_from_slice(&[0xdc, 0x0b]);
    unsigned.push(0);
    unsigned.push(3);
    unsigned.extend_from_slice(&compressed_pk);
    unsigned.push(0xff);
    unsigned.extend_from_slice(&96_u32.to_be_bytes());
    unsigned.extend_from_slice(&proof);
    unsigned
}

pub fn forge_tz4_reveal_without_proof(
    branch: [u8; 32],
    source_pkh: [u8; 20],
    compressed_pk: [u8; 48],
) -> Vec<u8> {
    let mut unsigned = Vec::with_capacity(110);
    unsigned.extend_from_slice(&branch);
    unsigned.extend_from_slice(&[107, 3]);
    unsigned.extend_from_slice(&source_pkh);
    unsigned.extend_from_slice(&[0xf4, 0x03]);
    unsigned.push(1);
    unsigned.extend_from_slice(&[0xdc, 0x0b]);
    unsigned.push(0);
    unsigned.push(3);
    unsigned.extend_from_slice(&compressed_pk);
    unsigned.push(0x00);
    unsigned
}

pub fn forge_tz4_transfer(
    branch: [u8; 32],
    source_pkh: [u8; 20],
    destination_tz1_pkh: [u8; 20],
) -> Vec<u8> {
    let mut unsigned = Vec::with_capacity(86);
    unsigned.extend_from_slice(&branch);
    unsigned.extend_from_slice(&[108, 3]);
    unsigned.extend_from_slice(&source_pkh);
    unsigned.extend_from_slice(&[0xf4, 0x03]);
    unsigned.push(2);
    unsigned.extend_from_slice(&[0xdc, 0x0b]);
    unsigned.push(0);
    unsigned.extend_from_slice(&[0xc0, 0x84, 0x3d]);
    unsigned.extend_from_slice(&[0, 0]);
    unsigned.extend_from_slice(&destination_tz1_pkh);
    unsigned.push(0);
    unsigned
}

pub fn check_tz4_reveal(unsigned: &[u8]) -> Result<(), String> {
    if unsigned.len() < 110 || unsigned[32..34] != [107, 3] || unsigned[60] != 3 {
        return Err("not a tz4 reveal in the synthetic layout".to_string());
    }
    let pk: [u8; 48] = unsigned[61..109].try_into().unwrap();
    if unsigned[34..54] != pkh_from_blpk(&pk) {
        return Err("revealed key does not match the source".to_string());
    }
    let proof: &[u8; 96] = match &unsigned[109..] {
        [0x00] => return Err("missing proof of possession".to_string()),
        [0xff, 0, 0, 0, 96, proof @ ..] => proof.try_into().map_err(|_| "wrong proof length")?,
        _ => return Err("malformed proof field".to_string()),
    };
    if !verify_pop(&pk, proof) {
        return Err("invalid proof of possession".to_string());
    }
    Ok(())
}
