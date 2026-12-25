//! WebAssembly bindings for the browser custody and compromise-response experiment.
//! Uses temporary synthetic keys only; kept outside production wallet flows.
use wasm_bindgen::prelude::*;

use super::{
    aggregate_two_signature_shares, build_signing_package, dkg_serialized, from_hex,
    refresh_serialized, repair_device_share, round1_commit_pair, round1_commit_single,
    round2_sign_single, sign_single_share_must_fail, sign_two_shares, tezos_digest, to_hex,
    verify_solana_signature, verify_tezos_signature, SerializedGroup,
};

fn group_to_json(group: &SerializedGroup) -> String {
    format!(
    "{{\"device\":\"{}\",\"service\":\"{}\",\"recovery\":\"{}\",\"public_key_package\":\"{}\",\"verifying_key\":\"{}\"}}",
    to_hex(&group.device),
    to_hex(&group.service),
    to_hex(&group.recovery),
    to_hex(&group.public_key_package),
    to_hex(&group.verifying_key),
  )
}

fn to_js_err(err: String) -> JsValue {
    JsValue::from_str(&err)
}

#[wasm_bindgen]
pub fn dkg_group_json() -> Result<String, JsValue> {
    let group = dkg_serialized().map_err(to_js_err)?;
    Ok(group_to_json(&group))
}

#[wasm_bindgen]
pub fn refresh_group_json(
    device_hex: &str,
    service_hex: &str,
    recovery_hex: &str,
    public_pkg_hex: &str,
    drop_delivery: bool,
) -> Result<String, JsValue> {
    let device = from_hex(device_hex).map_err(to_js_err)?;
    let service = from_hex(service_hex).map_err(to_js_err)?;
    let recovery = from_hex(recovery_hex).map_err(to_js_err)?;
    let public_pkg = from_hex(public_pkg_hex).map_err(to_js_err)?;
    let group = refresh_serialized(&device, &service, &recovery, &public_pkg, drop_delivery)
        .map_err(to_js_err)?;
    Ok(group_to_json(&group))
}

#[wasm_bindgen]
pub fn repair_device_share_hex(
    service_hex: &str,
    recovery_hex: &str,
    public_pkg_hex: &str,
) -> Result<String, JsValue> {
    let service = from_hex(service_hex).map_err(to_js_err)?;
    let recovery = from_hex(recovery_hex).map_err(to_js_err)?;
    let public_pkg = from_hex(public_pkg_hex).map_err(to_js_err)?;
    let repaired = repair_device_share(&service, &recovery, &public_pkg).map_err(to_js_err)?;
    Ok(to_hex(&repaired))
}

#[wasm_bindgen]
pub fn sign_two_shares_hex(
    share_a_hex: &str,
    share_b_hex: &str,
    public_pkg_hex: &str,
    message_hex: &str,
) -> Result<String, JsValue> {
    let share_a = from_hex(share_a_hex).map_err(to_js_err)?;
    let share_b = from_hex(share_b_hex).map_err(to_js_err)?;
    let public_pkg = from_hex(public_pkg_hex).map_err(to_js_err)?;
    let message = from_hex(message_hex).map_err(to_js_err)?;
    let sig = sign_two_shares(&share_a, &share_b, &public_pkg, &message).map_err(to_js_err)?;
    Ok(to_hex(&sig))
}

#[wasm_bindgen]
pub fn sign_single_share_hex(
    share_hex: &str,
    public_pkg_hex: &str,
    message_hex: &str,
) -> Result<String, JsValue> {
    let share = from_hex(share_hex).map_err(to_js_err)?;
    let public_pkg = from_hex(public_pkg_hex).map_err(to_js_err)?;
    let message = from_hex(message_hex).map_err(to_js_err)?;
    let sig = sign_single_share_must_fail(&share, &public_pkg, &message).map_err(to_js_err)?;
    Ok(to_hex(&sig))
}

#[wasm_bindgen]
pub fn round1_commit_pair_json(
    share_a_hex: &str,
    share_b_hex: &str,
    message_hex: &str,
) -> Result<String, JsValue> {
    let share_a = from_hex(share_a_hex).map_err(to_js_err)?;
    let share_b = from_hex(share_b_hex).map_err(to_js_err)?;
    let message = from_hex(message_hex).map_err(to_js_err)?;
    let r1 = round1_commit_pair(&share_a, &share_b, &message).map_err(to_js_err)?;
    Ok(format!(
    "{{\"id_a\":{},\"id_b\":{},\"nonces_a\":\"{}\",\"nonces_b\":\"{}\",\"signing_package\":\"{}\"}}",
    r1.id_a,
    r1.id_b,
    to_hex(&r1.nonces_a),
    to_hex(&r1.nonces_b),
    to_hex(&r1.signing_package),
  ))
}

#[wasm_bindgen]
pub fn round1_commit_single_json(share_hex: &str) -> Result<String, JsValue> {
    let share = from_hex(share_hex).map_err(to_js_err)?;
    let (nonces, commitments) = round1_commit_single(&share).map_err(to_js_err)?;
    Ok(format!(
        "{{\"nonces\":\"{}\",\"commitments\":\"{}\"}}",
        to_hex(&nonces),
        to_hex(&commitments),
    ))
}

#[wasm_bindgen]
pub fn build_signing_package_hex(
    device_commitments_hex: &str,
    service_commitments_hex: &str,
    message_hex: &str,
) -> Result<String, JsValue> {
    let device = from_hex(device_commitments_hex).map_err(to_js_err)?;
    let service = from_hex(service_commitments_hex).map_err(to_js_err)?;
    let message = from_hex(message_hex).map_err(to_js_err)?;
    let package = build_signing_package(&device, &service, &message).map_err(to_js_err)?;
    Ok(to_hex(&package))
}

#[wasm_bindgen]
pub fn round2_sign_single_hex(
    share_hex: &str,
    nonces_hex: &str,
    signing_package_hex: &str,
) -> Result<String, JsValue> {
    let share = from_hex(share_hex).map_err(to_js_err)?;
    let nonces = from_hex(nonces_hex).map_err(to_js_err)?;
    let package = from_hex(signing_package_hex).map_err(to_js_err)?;
    let sig_share = round2_sign_single(&share, &nonces, &package).map_err(to_js_err)?;
    Ok(to_hex(&sig_share))
}

#[wasm_bindgen]
pub fn aggregate_two_shares_hex(
    id_a: u16,
    sig_share_a_hex: &str,
    id_b: u16,
    sig_share_b_hex: &str,
    signing_package_hex: &str,
    public_pkg_hex: &str,
) -> Result<String, JsValue> {
    let sig_share_a = from_hex(sig_share_a_hex).map_err(to_js_err)?;
    let sig_share_b = from_hex(sig_share_b_hex).map_err(to_js_err)?;
    let package = from_hex(signing_package_hex).map_err(to_js_err)?;
    let public_pkg = from_hex(public_pkg_hex).map_err(to_js_err)?;
    let sig = aggregate_two_signature_shares(
        id_a,
        &sig_share_a,
        id_b,
        &sig_share_b,
        &package,
        &public_pkg,
    )
    .map_err(to_js_err)?;
    Ok(to_hex(&sig))
}

#[wasm_bindgen]
pub fn tezos_digest_hex(watermarked_message_hex: &str) -> Result<String, JsValue> {
    let message = from_hex(watermarked_message_hex).map_err(to_js_err)?;
    Ok(to_hex(&tezos_digest(&message)))
}

#[wasm_bindgen]
pub fn verify_solana_hex(
    public_key_hex: &str,
    message_hex: &str,
    signature_hex: &str,
) -> Result<bool, JsValue> {
    let public_key = from_hex(public_key_hex).map_err(to_js_err)?;
    let message = from_hex(message_hex).map_err(to_js_err)?;
    let signature = from_hex(signature_hex).map_err(to_js_err)?;
    Ok(verify_solana_signature(&public_key, &message, &signature))
}

#[wasm_bindgen]
pub fn verify_tezos_hex(
    public_key_hex: &str,
    watermarked_message_hex: &str,
    signature_hex: &str,
) -> Result<bool, JsValue> {
    let public_key = from_hex(public_key_hex).map_err(to_js_err)?;
    let message = from_hex(watermarked_message_hex).map_err(to_js_err)?;
    let signature = from_hex(signature_hex).map_err(to_js_err)?;
    Ok(verify_tezos_signature(&public_key, &message, &signature))
}
