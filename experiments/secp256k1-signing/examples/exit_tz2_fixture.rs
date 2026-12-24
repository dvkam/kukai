use std::{
  env, error::Error, fs, io::Write, os::unix::fs::OpenOptionsExt, path::Path, process::ExitCode,
};

use alloy_primitives::Address;
use tezos_crypto_rs::{
  hash::{HashTrait, PublicKeySecp256k1},
  PublicKeyWithHash,
};
use wallet_secp256k1_signing_experiment::{dkg, DEVICE, RECOVERY};

fn write_private(path: &Path, data: &[u8]) -> std::io::Result<()> {
  fs::OpenOptions::new()
    .write(true)
    .create_new(true)
    .mode(0o600)
    .open(path)?
    .write_all(data)
}

fn prepare(folder: &Path) -> Result<(), Box<dyn Error>> {
  fs::create_dir(folder)?;
  let tezos_dir = folder.join("tezos");
  let evm_dir = folder.join("evm");
  fs::create_dir(&tezos_dir)?;
  fs::create_dir(&evm_dir)?;

  // Two independent 2-of-3 keys: one dedicated to Tezos tz2 and a separate key for EVM.
  let tz2_shares = dkg();
  let evm_shares = dkg();
  let tz2_point = tz2_shares[usize::from(DEVICE)].shared_public_key();
  let evm_point = evm_shares[usize::from(DEVICE)].shared_public_key();
  if tz2_point == evm_point {
    return Err("Tezos tz2 and EVM fixture keys must be distinct".into());
  }

  let tz2_compressed = tz2_point.to_bytes(true);
  let tz2_sppk = PublicKeySecp256k1::try_from_bytes(&tz2_compressed)?;
  let tz2_address = tz2_sppk.pk_hash().to_b58check();
  for (role, filename) in [(DEVICE, "device"), (RECOVERY, "recovery")] {
    let share = &tz2_shares[usize::from(role)];
    if share.i != role {
      return Err("unexpected Tezos fixture participant index".into());
    }
    write_private(&tezos_dir.join(filename), &serde_json::to_vec(share)?)?;
  }
  write_private(&tezos_dir.join("public"), &tz2_compressed)?;
  write_private(&tezos_dir.join("tz2"), tz2_address.as_bytes())?;

  let evm_compressed = evm_point.to_bytes(true);
  let evm_uncompressed = evm_point.to_bytes(false);
  let evm_account = Address::from_raw_public_key(&evm_uncompressed[1..]);
  for (role, filename) in [(DEVICE, "device"), (RECOVERY, "recovery")] {
    let share = &evm_shares[usize::from(role)];
    if share.i != role {
      return Err("unexpected EVM fixture participant index".into());
    }
    write_private(&evm_dir.join(filename), &serde_json::to_vec(share)?)?;
  }
  write_private(&evm_dir.join("public"), &evm_compressed)?;
  write_private(&evm_dir.join("account"), evm_account.as_slice())?;
  Ok(())
}

fn run() -> Result<(), Box<dyn Error>> {
  let arguments: Vec<_> = env::args().skip(1).collect();
  match arguments.as_slice() {
    [verb, folder] if verb == "prepare" => prepare(Path::new(folder)),
    _ => Err("usage: exit_tz2_fixture prepare DIR".into()),
  }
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
