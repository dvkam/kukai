use std::{
  env, error::Error, fs, io::Write, os::unix::fs::OpenOptionsExt, path::Path, process::ExitCode,
};

use rand::rngs::OsRng;
use tz4_candidate_screen::{
  encode_tz4, pkh_from_blpk, random_scalar_be, trusted_dealer_split, DEVICE, RECOVERY,
};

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
  let primary_dir = folder.join("tz4");
  let other_dir = folder.join("other");
  fs::create_dir(&primary_dir)?;
  fs::create_dir(&other_dir)?;

  let mut rng = OsRng;
  let primary_sk = random_scalar_be(&mut rng)?;
  let primary_slope = random_scalar_be(&mut rng)?;
  let primary_shares = trusted_dealer_split(&primary_sk, &primary_slope)?;
  let primary_pk = primary_shares[0].group_pk()?;
  let primary_tz4 = encode_tz4(&pkh_from_blpk(&primary_pk));

  let other_sk = random_scalar_be(&mut rng)?;
  let other_slope = random_scalar_be(&mut rng)?;
  let other_shares = trusted_dealer_split(&other_sk, &other_slope)?;
  let other_pk = other_shares[0].group_pk()?;
  if primary_pk == other_pk {
    return Err("primary and secondary fixture keys must be distinct".into());
  }

  for (role, filename, share) in [
    (DEVICE, "device", &primary_shares[0]),
    (RECOVERY, "recovery", &primary_shares[2]),
  ] {
    if share.index != role {
      return Err("unexpected fixture participant index".into());
    }
    write_private(&primary_dir.join(filename), &serde_json::to_vec(share)?)?;
  }
  write_private(&primary_dir.join("public"), &primary_pk)?;
  write_private(&primary_dir.join("tz4"), primary_tz4.as_bytes())?;

  write_private(
    &other_dir.join("recovery"),
    &serde_json::to_vec(&other_shares[2])?,
  )?;
  write_private(&other_dir.join("public"), &other_pk)?;
  Ok(())
}

fn run() -> Result<(), Box<dyn Error>> {
  let arguments: Vec<_> = env::args().skip(1).collect();
  match arguments.as_slice() {
    [verb, folder] if verb == "prepare" => prepare(Path::new(folder)),
    _ => Err("usage: exit_tz4_fixture prepare DIR".into()),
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
