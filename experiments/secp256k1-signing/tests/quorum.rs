mod support;

use std::time::Instant;

use alloy_consensus::{transaction::SignerRecoverable, SignableTransaction, TxEnvelope};
use alloy_eips::eip2718::{Decodable2718, Encodable2718};
use alloy_primitives::{Address, Signature, U256};
use cggmp24::{
  generic_ec::{Point, Scalar},
  key_share::{reconstruct_secret_key, AnyKeyShare},
  supported_curves::Secp256k1,
  PartialSignature,
};
use wallet_secp256k1_signing_experiment::{
  data_to_sign, evm_signature, generate_presignatures, threshold_sign_cggmp,
};

#[test]
fn device_and_recovery_shares_reconstruct_without_service_share() {
  let mut shares = support::dkg();
  let public = shares[0].shared_public_key();
  drop(shares.remove(1));
  let secret = reconstruct_secret_key(&shares).unwrap();
  assert_eq!(Point::generator() * &secret, public);
  let exported = k256::ecdsa::SigningKey::from_slice(&secret.as_ref().to_be_bytes()).unwrap();
  let account = Address::from_raw_public_key(&public.to_bytes(false)[1..]);
  for chain in [1, 8453] {
    let tx = support::transfer(chain);
    let (signature, recovery_id) = exported
      .sign_prehash_recoverable(tx.signature_hash().as_slice())
      .unwrap();
    let signature = Signature::from_signature_and_parity(signature, recovery_id.is_y_odd());
    assert_eq!(tx.into_signed(signature).recover_signer().unwrap(), account);
  }
  for share in shares {
    assert!(reconstruct_secret_key(&[share]).is_err());
  }
}

#[test]
fn duplicate_and_mixed_key_shares_cannot_reconstruct() {
  let shares = support::dkg();
  let other = support::dkg();
  assert!(reconstruct_secret_key(&[shares[0].clone(), shares[0].clone()]).is_err());
  assert!(reconstruct_secret_key(&[shares[0].clone(), other[2].clone()]).is_err());
}

#[test]
fn user_quorum_signs_ethereum_and_base_transactions_without_service() {
  let mut shares = support::complete_dkg();
  let public = shares[0].shared_public_key().to_bytes(false);
  let account = Address::from_raw_public_key(&public[1..]);
  for key in &shares {
    let id = support::execution_id();
    let data = cggmp24::DataToSign::digest::<sha3::Keccak256>(b"insufficient quorum probe");
    let rejected = round_based::sim::run(1, |i, party| async move {
      cggmp24::signing(cggmp24::ExecutionId::new(&id), i, &[key.i], key)
        .sign(&mut rand_core::OsRng, party, &data)
        .await
    })
    .unwrap()
    .into_vec();
    assert_eq!(rejected.len(), 1);
    assert!(rejected[0].is_err());
  }
  drop(shares.remove(1));

  for chain in [1, 8453] {
    let tx = support::transfer(chain);
    let signature = support::threshold_sign(&shares, &tx);
    let envelope: TxEnvelope = tx.clone().into_signed(signature).into();
    let encoded = envelope.encoded_2718();
    let decoded = TxEnvelope::decode_2718_exact(&encoded).unwrap();
    assert_eq!(decoded, envelope);
    assert_eq!(decoded.recover_signer().unwrap(), account);
    let mut changed_value = tx.clone();
    changed_value.value += U256::from(1);
    assert_ne!(
      changed_value
        .into_signed(signature)
        .recover_signer()
        .unwrap(),
      account
    );
    let mut changed_chain = tx;
    changed_chain.chain_id = if chain == 1 { 8453 } else { 1 };
    assert_ne!(
      changed_chain
        .into_signed(signature)
        .recover_signer()
        .unwrap(),
      account
    );
  }

  // Cloning is deliberate here: it models an implementation that kept a copy instead of
  // consuming the presignature once. Both messages verify, and their reused nonce exposes the key.
  let (presignatures, commitments) = generate_presignatures(&shares);
  let first_tx = support::transfer(1);
  let mut second_tx = support::transfer(1);
  second_tx.nonce += 1;
  let first_data = data_to_sign(&first_tx);
  let second_data = data_to_sign(&second_tx);
  assert_ne!(first_data.to_scalar(), second_data.to_scalar());
  let first_partials: Vec<_> = presignatures
    .iter()
    .cloned()
    .map(|presignature| presignature.issue_partial_signature(first_data))
    .collect();
  let second_partials: Vec<_> = presignatures
    .iter()
    .cloned()
    .map(|presignature| presignature.issue_partial_signature(second_data))
    .collect();
  let first_signature =
    PartialSignature::combine(&first_partials, &commitments, first_data).unwrap();
  let second_signature =
    PartialSignature::combine(&second_partials, &commitments, second_data).unwrap();
  first_signature
    .verify(&shares[0].shared_public_key(), &first_data)
    .unwrap();
  second_signature
    .verify(&shares[0].shared_public_key(), &second_data)
    .unwrap();

  // Use the raw partial sums rather than Signature::s because combine applies low-s normalization.
  let first_sigma: Scalar<Secp256k1> = first_partials.iter().map(|partial| partial.sigma).sum();
  let second_sigma: Scalar<Secp256k1> = second_partials.iter().map(|partial| partial.sigma).sum();
  let first_message = first_data.to_scalar();
  let second_message = second_data.to_scalar();
  // CGGMP's sigma equation uses the inverted nonce q: sigma = q * message + q * r * secret.
  let reused_inverse_nonce =
    (first_sigma - second_sigma) * (first_message - second_message).invert().unwrap();
  let r = Scalar::from(first_signature.r);
  let extracted_secret = (first_sigma - reused_inverse_nonce * first_message)
    * (reused_inverse_nonce * r).invert().unwrap();
  assert_eq!(
    Point::generator() * extracted_secret,
    shares[0].shared_public_key()
  );

  // Dealerless auxiliary generation already stores CRT data for each signer's own Pedersen
  // modulus. Measure the marginal cost and benefit of adding optional multiexponentiation tables.
  assert!(shares.iter().all(|share| {
    share.aux.pedersen_params[usize::from(share.core.i)]
      .crt
      .is_some()
  }));
  let started = Instant::now();
  let optimization = support::precompute_multiexp_tables(&shares);
  eprintln!(
    "phase=precompute_multiexp_tables elapsed_ms={} serialized_bytes_before={} serialized_bytes_after={} multiexp_table_bytes_per_share={}",
    started.elapsed().as_millis(),
    optimization.serialized_bytes_before,
    optimization.serialized_bytes_after,
    optimization.multiexp_table_bytes_per_share
  );
  assert!(optimization.serialized_bytes_after > optimization.serialized_bytes_before);
  for nonce in 7..10 {
    let mut optimized_tx = support::transfer(1);
    optimized_tx.nonce = nonce;
    let started = Instant::now();
    let optimized_cggmp = threshold_sign_cggmp(&optimization.shares, &optimized_tx);
    eprintln!(
      "phase=precomputed_sign chain_id=1 elapsed_ms={}",
      started.elapsed().as_millis()
    );
    let optimized_signature = evm_signature(&optimization.shares, &optimized_tx, optimized_cggmp);
    assert_eq!(
      optimized_tx
        .into_signed(optimized_signature)
        .recover_signer()
        .unwrap(),
      account
    );
  }

  // Only long-lived key packages are serialized. Nonces and presignatures never enter the backup.
  let backup = serde_json::to_vec(&shares).unwrap();
  let restored: Vec<cggmp24::KeyShare<cggmp24::supported_curves::Secp256k1>> =
    serde_json::from_slice(&backup).unwrap();
  let tx = support::transfer(8453);
  let signature = support::threshold_sign(&restored, &tx);
  assert_eq!(tx.into_signed(signature).recover_signer().unwrap(), account);
  // Restoration did not replace the original shares. A retained old quorum still has the key.
  let original_key = reconstruct_secret_key(&shares).unwrap();
  let restored_key = reconstruct_secret_key(&restored).unwrap();
  assert_eq!(
    Point::generator() * original_key,
    Point::generator() * restored_key
  );
}
