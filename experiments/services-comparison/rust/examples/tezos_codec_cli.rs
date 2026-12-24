//! Minimal CLI for live differential testing of the Rust Tezos U025 codec against Taquito 25.1.1.

use std::env;
use wallet_services_comparison_experiment::tezos_codec::{
  decode_blsig_b58check, decode_branch_b58check, decode_unsigned_op_strict, encode_blsig_b58check,
  encode_branch_b58check, encode_unsigned_op, ContractAddress, ImplicitAddress, PublicKey,
  RevealOp, TransactionOp, UnsignedManagerOp,
};

fn decode_hex(hex: &str) -> Result<Vec<u8>, String> {
  if !hex.len().is_multiple_of(2) {
    return Err("odd hex length".into());
  }
  (0..hex.len())
    .step_by(2)
    .map(|i| u8::from_str_radix(&hex[i..i + 2], 16).map_err(|e| e.to_string()))
    .collect()
}

fn encode_hex(bytes: &[u8]) -> String {
  let mut out = String::with_capacity(bytes.len() * 2);
  for b in bytes {
    use std::fmt::Write;
    let _ = write!(&mut out, "{b:02x}");
  }
  out
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
  let args: Vec<String> = env::args().skip(1).collect();
  match args.first().map(String::as_str) {
    Some("encode-tx") => {
      if args.len() != 9 {
        return Err(
          "usage: encode-tx <branch> <source> <fee> <counter> <gas> <storage> <amount> <dest>"
            .into(),
        );
      }
      let op = UnsignedManagerOp::Transaction(TransactionOp {
        branch: decode_branch_b58check(&args[1]).map_err(|e| format!("{e:?}"))?,
        source: ImplicitAddress::from_b58check(&args[2]).map_err(|e| format!("{e:?}"))?,
        fee: args[3].parse()?,
        counter: args[4].parse()?,
        gas_limit: args[5].parse()?,
        storage_limit: args[6].parse()?,
        amount: args[7].parse()?,
        destination: ContractAddress::from_b58check(&args[8]).map_err(|e| format!("{e:?}"))?,
      });
      println!("{}", encode_hex(&encode_unsigned_op(&op)));
      Ok(())
    }
    Some("encode-reveal") => {
      if args.len() != 8 && args.len() != 9 {
        return Err(
          "usage: encode-reveal <branch> <source> <fee> <counter> <gas> <storage> <pubkey> [proof]"
            .into(),
        );
      }
      let proof = if args.len() == 9 && !args[8].is_empty() {
        Some(decode_blsig_b58check(&args[8]).map_err(|e| format!("{e:?}"))?)
      } else {
        None
      };
      let op = UnsignedManagerOp::Reveal(RevealOp {
        branch: decode_branch_b58check(&args[1]).map_err(|e| format!("{e:?}"))?,
        source: ImplicitAddress::from_b58check(&args[2]).map_err(|e| format!("{e:?}"))?,
        fee: args[3].parse()?,
        counter: args[4].parse()?,
        gas_limit: args[5].parse()?,
        storage_limit: args[6].parse()?,
        public_key: PublicKey::from_b58check(&args[7]).map_err(|e| format!("{e:?}"))?,
        proof,
      });
      println!("{}", encode_hex(&encode_unsigned_op(&op)));
      Ok(())
    }
    Some("decode") => {
      if args.len() != 2 {
        return Err("usage: decode <hex>".into());
      }
      let bytes = decode_hex(&args[1])?;
      let op = decode_unsigned_op_strict(&bytes).map_err(|e| format!("{e:?}"))?;
      match op {
        UnsignedManagerOp::Transaction(tx) => {
          println!(
            "{{\"kind\":\"transaction\",\"branch\":\"{}\",\"source\":\"{}\",\"fee\":\"{}\",\"counter\":\"{}\",\"gas_limit\":\"{}\",\"storage_limit\":\"{}\",\"amount\":\"{}\",\"destination\":\"{}\"}}",
            encode_branch_b58check(&tx.branch),
            tx.source.to_b58check(),
            tx.fee,
            tx.counter,
            tx.gas_limit,
            tx.storage_limit,
            tx.amount,
            tx.destination.to_b58check()
          );
        }
        UnsignedManagerOp::Reveal(rev) => {
          let proof_field = match rev.proof {
            Some(p) => format!(",\"proof\":\"{}\"", encode_blsig_b58check(&p)),
            None => String::new(),
          };
          println!(
            "{{\"kind\":\"reveal\",\"branch\":\"{}\",\"source\":\"{}\",\"fee\":\"{}\",\"counter\":\"{}\",\"gas_limit\":\"{}\",\"storage_limit\":\"{}\",\"public_key\":\"{}\"{}}}",
            encode_branch_b58check(&rev.branch),
            rev.source.to_b58check(),
            rev.fee,
            rev.counter,
            rev.gas_limit,
            rev.storage_limit,
            rev.public_key.to_b58check(),
            proof_field
          );
        }
      }
      Ok(())
    }
    _ => Err("expected subcommand: encode-tx | encode-reveal | decode".into()),
  }
}
