use std::{
  env, error::Error, fs, io::Write, os::unix::fs::OpenOptionsExt, path::Path, process::ExitCode,
};

use wallet_p256_signing_experiment::{dkg, DEVICE, RECOVERY};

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
  let shares = dkg();
  let public = shares[usize::from(DEVICE)]
    .shared_public_key()
    .to_bytes(true);
  if public.len() != 33 {
    return Err("expected 33-byte compressed P-256 public key".into());
  }
  for (role, filename) in [(DEVICE, "device"), (RECOVERY, "recovery")] {
    let share = &shares[usize::from(role)];
    if share.i != role {
      return Err("unexpected fixture participant index".into());
    }
    write_private(&folder.join(filename), &serde_json::to_vec(share)?)?;
  }
  write_private(&folder.join("account"), &public)?;
  write_private(&folder.join("public"), &public)?;
  Ok(())
}

fn run() -> Result<(), Box<dyn Error>> {
  let arguments: Vec<_> = env::args().skip(1).collect();
  match arguments.as_slice() {
    [verb, folder] if verb == "prepare" => prepare(Path::new(folder)),
    _ => Err("usage: exit_tz3_fixture prepare DIR".into()),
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
