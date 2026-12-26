use std::{
  env,
  error::Error,
  fs,
  io::{self, Write},
  process::ExitCode,
};

use tz4_candidate_screen::{
  combine_partial_signatures, decode_blsk_to_be, decode_tz1, encode_blpk, encode_blsig,
  encode_blsk_from_be, encode_tz4, forge_tz1_to_tz4_transfer, forge_tz4_reveal_with_proof,
  forge_tz4_transfer, partial_sign, pk_from_sk_be, pkh_from_blpk, reconstruct_secret_be,
  sign_operation_full_key, sign_pop_full_key, verify_operation_signature, verify_pop,
  watermark_operation, TrustedDealerShare, DEVICE, GENERIC_WATERMARK, PARTICIPANTS, POP_DST,
  RECOVERY, SIGN_DST, SYNTHETIC_BRANCH, THRESHOLD,
};

const SYNTHETIC_TZ1: &str = "tz1YW31pcYhHMacKHZbZUTBVXXTptpDKLUEK";

fn read_share(file: &str, role: u16) -> Result<TrustedDealerShare, Box<dyn Error>> {
  let bytes = fs::read(file).map_err(|error| format!("{file}: {error}"))?;
  let share: TrustedDealerShare =
    serde_json::from_slice(&bytes).map_err(|_| format!("invalid {file} key share"))?;
  if share.index != role || share.participants != PARTICIPANTS || share.threshold != THRESHOLD {
    return Err(format!("unexpected {file} role or quorum").into());
  }
  Ok(share)
}

fn sign_operation(
  device: &TrustedDealerShare,
  recovery: &TrustedDealerShare,
  secret_be: &[u8; 32],
  pk: &[u8; 48],
  unsigned: &[u8],
) -> Result<serde_json::Value, Box<dyn Error>> {
  let watermarked = watermark_operation(unsigned, GENERIC_WATERMARK);
  let threshold_sig = combine_partial_signatures(&[
    partial_sign(device, &watermarked, SIGN_DST)?,
    partial_sign(recovery, &watermarked, SIGN_DST)?,
  ])?;
  let reconstructed_sig = sign_operation_full_key(secret_be, &watermarked)?;
  if threshold_sig != reconstructed_sig {
    return Err("threshold signature differs from reconstructed key signature".into());
  }
  if !verify_operation_signature(pk, &watermarked, &threshold_sig) {
    return Err("blst operation signature verification failed".into());
  }
  Ok(serde_json::json!({
    "unsigned_hex": hex::encode(unsigned),
    "signature": encode_blsig(&threshold_sig),
  }))
}

fn run() -> Result<(), Box<dyn Error>> {
  if env::args_os().len() != 1 {
    return Err("usage: exit_tz4_transfer (takes no positional arguments)".into());
  }
  let expected_public = fs::read("public").map_err(|error| format!("public: {error}"))?;
  let expected_tz4 = fs::read_to_string("tz4").map_err(|error| format!("tz4: {error}"))?;
  let device = read_share("device", DEVICE)?;
  let recovery = read_share("recovery", RECOVERY)?;
  let pk = device.group_pk()?;
  if recovery.group_pk()? != pk {
    return Err("retained shares represent different keys".into());
  }
  if pk.as_slice() != expected_public.as_slice() {
    return Err("retained shares differ from pinned public key".into());
  }
  let source_pkh = pkh_from_blpk(&pk);
  let tz4_address = encode_tz4(&source_pkh);
  if tz4_address != expected_tz4.trim() {
    return Err("retained shares differ from pinned tz4 address".into());
  }

  let secret_be = reconstruct_secret_be(&[device.clone(), recovery.clone()])?;
  if pk_from_sk_be(&secret_be)? != pk {
    return Err("reconstructed key differs from expected public key".into());
  }
  // Verify Tezos little-endian BLsk round-trip in memory without emitting secret material.
  let blsk = encode_blsk_from_be(&secret_be);
  if decode_blsk_to_be(&blsk)? != secret_be {
    return Err("BLsk little-endian roundtrip failed".into());
  }

  let threshold_pop = combine_partial_signatures(&[
    partial_sign(&device, &pk, POP_DST)?,
    partial_sign(&recovery, &pk, POP_DST)?,
  ])?;
  let reconstructed_pop = sign_pop_full_key(&secret_be, &pk)?;
  if threshold_pop != reconstructed_pop {
    return Err("threshold proof of possession differs from reconstructed key proof".into());
  }
  if !verify_pop(&pk, &threshold_pop) {
    return Err("blst reveal proof of possession verification failed".into());
  }

  let dest_tz1_pkh = decode_tz1(SYNTHETIC_TZ1)?;
  let reveal = forge_tz4_reveal_with_proof(SYNTHETIC_BRANCH, source_pkh, pk, threshold_pop);
  let transfer = forge_tz4_transfer(SYNTHETIC_BRANCH, source_pkh, dest_tz1_pkh);
  let recipient_transfer = forge_tz1_to_tz4_transfer(SYNTHETIC_BRANCH, dest_tz1_pkh, source_pkh);

  let mut reveal_json = sign_operation(&device, &recovery, &secret_be, &pk, &reveal)?;
  reveal_json["proof"] = serde_json::Value::String(encode_blsig(&threshold_pop));

  let payload = serde_json::json!({
    "tz4": tz4_address,
    "blpk": encode_blpk(&pk),
    "blsk_roundtrip_verified_in_memory": true,
    "reveal": reveal_json,
    "transfer": sign_operation(&device, &recovery, &secret_be, &pk, &transfer)?,
    "recipient_transfer_hex": hex::encode(recipient_transfer),
  });
  let mut stdout = io::stdout().lock();
  serde_json::to_writer(&mut stdout, &payload)?;
  writeln!(stdout)?;
  Ok(())
}

fn main() -> ExitCode {
  match run() {
    Ok(()) => ExitCode::SUCCESS,
    Err(error) => {
      eprintln!("{error}");
      ExitCode::FAILURE
    }
  }
}
