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
  supported_curves::Secp256k1,
};
use k256::ecdsa::{
  signature::hazmat::{PrehashSigner, PrehashVerifier},
  Signature as K256Signature, SigningKey, VerifyingKey,
};
use tezos_crypto_rs::{
  hash::{ContractTz1Hash, HashTrait, PublicKeySecp256k1, Secp256k1Signature},
  PublicKeySignatureVerifier, PublicKeyWithHash,
};
use wallet_secp256k1_signing_experiment::{
  tezos::{
    forge_tz2_reveal, forge_tz2_transfer, is_low_s, tezos_digest, watermark_operation,
    GENERIC_WATERMARK, SYNTHETIC_BRANCH,
  },
  DEVICE, PARTICIPANTS, RECOVERY, THRESHOLD,
};

const DESTINATION_TZ1: &str = "tz1YW31pcYhHMacKHZbZUTBVXXTptpDKLUEK";

fn read_share(file: &str, role: u16) -> Result<IncompleteKeyShare<Secp256k1>, Box<dyn Error>> {
  let bytes = fs::read(file).map_err(|error| format!("{file}: {error}"))?;
  let share: IncompleteKeyShare<Secp256k1> =
    serde_json::from_slice(&bytes).map_err(|_| format!("invalid {file} key share"))?;
  if share.i != role || share.n() != PARTICIPANTS || share.min_signers() != THRESHOLD {
    return Err(format!("unexpected {file} role or quorum").into());
  }
  Ok(share)
}

fn encode_hex(bytes: &[u8]) -> String {
  let mut out = String::with_capacity(bytes.len() * 2);
  for byte in bytes {
    use std::fmt::Write as _;
    let _ = write!(&mut out, "{byte:02x}");
  }
  out
}

fn sign_operation(
  signing_key: &SigningKey,
  verifying_key: &VerifyingKey,
  sppk: &PublicKeySecp256k1,
  unsigned: &[u8],
) -> Result<serde_json::Value, Box<dyn Error>> {
  let watermarked = watermark_operation(unsigned, GENERIC_WATERMARK);
  let digest = tezos_digest(&watermarked);
  let signature: K256Signature = signing_key.sign_prehash(&digest)?;
  let raw64: [u8; 64] = signature.to_bytes().into();
  let s: [u8; 32] = raw64[32..].try_into()?;
  if !is_low_s(&s) {
    return Err("signature is not low-S normalized".into());
  }
  verifying_key.verify_prehash(&digest, &signature)?;
  let spsig = Secp256k1Signature::try_from_bytes(&raw64)?;
  if !sppk.verify_signature(&spsig, &watermarked)? {
    return Err("tezos_crypto_rs signature verification failed".into());
  }
  Ok(serde_json::json!({
    "unsigned_hex": encode_hex(unsigned),
    "signature": spsig.to_b58check(),
  }))
}

fn run() -> Result<(), Box<dyn Error>> {
  if env::args_os().len() != 1 {
    return Err("usage: exit_tz2_transfer (takes no positional arguments)".into());
  }
  let expected_public = fs::read("public").map_err(|error| format!("public: {error}"))?;
  let expected_tz2 = fs::read_to_string("tz2").map_err(|error| format!("tz2: {error}"))?;
  let device = read_share("device", DEVICE)?;
  let recovery = read_share("recovery", RECOVERY)?;
  let public = device.shared_public_key();
  if recovery.shared_public_key() != public {
    return Err("retained shares represent different keys".into());
  }
  let compressed = public.to_bytes(true);
  if compressed.as_ref() != expected_public.as_slice() {
    return Err("retained shares differ from pinned public key".into());
  }
  let compressed_arr: [u8; 33] = compressed.as_ref().try_into()?;
  let sppk = PublicKeySecp256k1::try_from_bytes(&compressed_arr)?;
  let pkh = sppk.pk_hash();
  let tz2_address = pkh.to_b58check();
  if tz2_address != expected_tz2.trim() {
    return Err("retained shares differ from pinned tz2 address".into());
  }

  let secret = reconstruct_secret_key(&[device, recovery])?;
  if Point::generator() * &secret != public {
    return Err("reconstructed key differs from expected public key".into());
  }
  // Conventional 32-byte secp256k1 private key export kept in memory only.
  let signing_key = SigningKey::from_slice(&secret.as_ref().to_be_bytes())?;
  let verifying_key = VerifyingKey::from_sec1_bytes(&compressed_arr)?;

  let source_pkh: [u8; 20] = pkh.as_ref().try_into()?;
  let dest_pkh: [u8; 20] = ContractTz1Hash::from_b58check(DESTINATION_TZ1)?
    .as_ref()
    .try_into()?;
  let reveal = forge_tz2_reveal(SYNTHETIC_BRANCH, source_pkh, compressed_arr);
  let transfer = forge_tz2_transfer(SYNTHETIC_BRANCH, source_pkh, dest_pkh);

  let payload = serde_json::json!({
    "tz2": tz2_address,
    "sppk": sppk.to_b58check(),
    "reveal": sign_operation(&signing_key, &verifying_key, &sppk, &reveal)?,
    "transfer": sign_operation(&signing_key, &verifying_key, &sppk, &transfer)?,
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
