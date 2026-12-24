use std::{
  env,
  error::Error,
  fs,
  io::{self, Write},
  process::ExitCode,
};

use cggmp24::{
  generic_ec::Point,
  key_share::{reconstruct_secret_key, IncompleteKeyShare},
  supported_curves::Secp256r1,
};
use wallet_p256_signing_experiment::{
  tezos::{
    decode_p2sk, encode_p2sig, encode_p2sk, forge_u025_tz3_reveal, forge_u025_tz3_transfer,
    hex_encode, is_canonical_low_s, p256_public_key_hash, sign_exported_scalar, SYNTHETIC_BRANCH,
    SYNTHETIC_FEE, SYNTHETIC_GAS_LIMIT, SYNTHETIC_REVEAL_COUNTER, SYNTHETIC_STORAGE_LIMIT,
    SYNTHETIC_TRANSFER_AMOUNT, SYNTHETIC_TRANSFER_COUNTER, SYNTHETIC_TZ1_DESTINATION,
  },
  DEVICE, PARTICIPANTS, RECOVERY, THRESHOLD,
};

fn read_share(file: &str, role: u16) -> Result<IncompleteKeyShare<Secp256r1>, Box<dyn Error>> {
  let bytes = fs::read(file).map_err(|error| format!("{file}: {error}"))?;
  let share: IncompleteKeyShare<Secp256r1> =
    serde_json::from_slice(&bytes).map_err(|_| format!("invalid {file} key share"))?;
  if share.i != role || share.n() != PARTICIPANTS || share.min_signers() != THRESHOLD {
    return Err(format!("unexpected {file} role or quorum").into());
  }
  Ok(share)
}

fn run() -> Result<(), Box<dyn Error>> {
  let arguments: Vec<_> = env::args().skip(1).collect();
  if !arguments.is_empty() {
    return Err("usage: exit_tz3_transfer (reads device, recovery, account from cwd)".into());
  }
  let account = fs::read("account").map_err(|error| format!("account: {error}"))?;
  let device = read_share("device", DEVICE)?;
  let recovery = read_share("recovery", RECOVERY)?;
  let public = device.shared_public_key();
  if recovery.shared_public_key() != public {
    return Err("retained shares represent different keys".into());
  }
  let compressed_pk: [u8; 33] = public
    .to_bytes(true)
    .as_bytes()
    .try_into()
    .map_err(|_| "expected 33-byte compressed P-256 public key")?;
  if compressed_pk.as_slice() != account.as_slice() {
    return Err("retained shares differ from expected account".into());
  }

  let secret = reconstruct_secret_key(&[device, recovery])?;
  if Point::generator() * &secret != public {
    return Err("reconstructed key differs from expected public key".into());
  }
  let scalar_bytes: [u8; 32] = secret
    .as_ref()
    .to_be_bytes()
    .as_bytes()
    .try_into()
    .map_err(|_| "expected 32-byte P-256 scalar")?;

  // Verify standard Tezos p2sk export round-trip in memory without writing or printing it.
  let p2sk = encode_p2sk(&scalar_bytes);
  if decode_p2sk(&p2sk)? != scalar_bytes {
    return Err("p2sk export round-trip mismatch".into());
  }

  let pkh = p256_public_key_hash(&compressed_pk);
  let reveal = forge_u025_tz3_reveal(
    &SYNTHETIC_BRANCH,
    &compressed_pk,
    SYNTHETIC_FEE,
    SYNTHETIC_REVEAL_COUNTER,
    SYNTHETIC_GAS_LIMIT,
    SYNTHETIC_STORAGE_LIMIT,
  );
  let transfer = forge_u025_tz3_transfer(
    &SYNTHETIC_BRANCH,
    &pkh,
    &SYNTHETIC_TZ1_DESTINATION,
    SYNTHETIC_FEE,
    SYNTHETIC_TRANSFER_COUNTER,
    SYNTHETIC_GAS_LIMIT,
    SYNTHETIC_STORAGE_LIMIT,
    SYNTHETIC_TRANSFER_AMOUNT,
  );

  let reveal_sig = sign_exported_scalar(&scalar_bytes, &reveal)?;
  let transfer_sig = sign_exported_scalar(&scalar_bytes, &transfer)?;
  if !is_canonical_low_s(&reveal_sig) || !is_canonical_low_s(&transfer_sig) {
    return Err("non-canonical high-S signature produced".into());
  }

  let mut stdout = io::stdout().lock();
  writeln!(stdout, "{}", hex_encode(&reveal))?;
  writeln!(stdout, "{}", encode_p2sig(&reveal_sig))?;
  writeln!(stdout, "{}", hex_encode(&transfer))?;
  writeln!(stdout, "{}", encode_p2sig(&transfer_sig))?;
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
