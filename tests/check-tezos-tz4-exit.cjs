const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { createRequire } = require('node:module');
const { LocalForger, ProtocolsHash, VERSION } = require('@taquito/local-forging');
const { sign } = require('tweetnacl');
const reference = require('../experiments/tezos-encoding/references.json');
const synthetic = require('../experiments/tezos-encoding/synthetic.json');

// Resolve the utils paired with @taquito/local-forging (the lockfile also includes older releases).
const requireForger = createRequire(require.resolve('@taquito/local-forging'));
const {
  b58Encode,
  b58DecodeAndCheckPrefix,
  getPkhfromPk,
  PrefixV2,
  verifySignature,
  VERSION: utilsVersion
} = requireForger('@taquito/utils');

const forger = new LocalForger(ProtocolsHash.PsUshuai9);
const managerWatermark = Uint8Array.of(0x03);

function mutateTail(encoded) {
  const last = encoded[encoded.length - 1];
  return `${encoded.slice(0, -1)}${last === '1' ? '2' : '1'}`;
}

async function main() {
  assert.deepEqual(VERSION, reference.taquito);
  assert.deepEqual(utilsVersion, reference.taquito);

  const primaryPublic = readFileSync(process.argv[2]);
  const otherPublic = readFileSync(process.argv[3]);
  assert.equal(primaryPublic.length, 48, 'pinned compressed BLS12-381 G1 public key length');
  assert.equal(otherPublic.length, 48, 'separate compressed BLS12-381 G1 public key length');
  assert.notEqual(Buffer.compare(primaryPublic, otherPublic), 0, 'primary and secondary keys must be distinct');

  const blpk = b58Encode(primaryPublic, PrefixV2.BLS12_381PublicKey);
  const source = getPkhfromPk(blpk);
  assert.ok(blpk.startsWith('BLpk'));
  assert.ok(source.startsWith('tz4'));

  const otherBlpk = b58Encode(otherPublic, PrefixV2.BLS12_381PublicKey);
  const otherTz4 = getPkhfromPk(otherBlpk);
  assert.notEqual(blpk, otherBlpk);
  assert.notEqual(source, otherTz4);

  // Public test seed for the synthetic tz1 counterparty matching check-tezos-exit.cjs / check-tezos-tz2-exit.cjs.
  const counterpartyKey = sign.keyPair.fromSeed(new Uint8Array(32).fill(0xa5)).publicKey;
  const tz1Address = getPkhfromPk(b58Encode(counterpartyKey, PrefixV2.Ed25519PublicKey));

  const payload = JSON.parse(readFileSync(0, 'utf8'));
  assert.equal(payload.tz4, source, 'signer tz4 address matches Taquito derivation');
  assert.equal(payload.blpk, blpk, 'signer BLpk matches Taquito derivation');
  assert.equal(payload.blsk_roundtrip_verified_in_memory, true);

  const [proofRaw, proofPrefix] = b58DecodeAndCheckPrefix(payload.reveal.proof, [
    PrefixV2.BLS12_381Signature
  ]);
  assert.equal(proofPrefix, PrefixV2.BLS12_381Signature);
  assert.equal(proofRaw.length, 96);

  const [revealRawSig, revealPrefix] = b58DecodeAndCheckPrefix(payload.reveal.signature, [
    PrefixV2.BLS12_381Signature
  ]);
  assert.equal(revealPrefix, PrefixV2.BLS12_381Signature);
  assert.equal(revealRawSig.length, 96);

  const [transferRawSig, transferPrefix] = b58DecodeAndCheckPrefix(payload.transfer.signature, [
    PrefixV2.BLS12_381Signature
  ]);
  assert.equal(transferPrefix, PrefixV2.BLS12_381Signature);
  assert.equal(transferRawSig.length, 96);

  const revealOperation = {
    branch: synthetic.branch,
    contents: [
      {
        kind: 'reveal',
        source,
        fee: synthetic.transaction.fee,
        counter: '1',
        gas_limit: synthetic.transaction.gas_limit,
        storage_limit: synthetic.transaction.storage_limit,
        public_key: blpk,
        proof: payload.reveal.proof
      }
    ]
  };
  const transferContent = { ...synthetic.transaction, source, counter: '2', destination: tz1Address };
  const transferOperation = { branch: synthetic.branch, contents: [transferContent] };
  const recipientTransferOperation = {
    branch: synthetic.branch,
    contents: [{ ...synthetic.transaction, source: tz1Address, counter: '1', destination: source }]
  };

  const expectedReveal = await forger.forge(revealOperation);
  const expectedTransfer = await forger.forge(transferOperation);
  const expectedRecipientTransfer = await forger.forge(recipientTransferOperation);
  assert.equal(expectedReveal.length / 2, 210, 'U025 tz4 reveal with proof is 210 bytes');
  assert.equal(expectedTransfer.length / 2, 86, 'U025 tz4 -> tz1 transfer is 86 bytes');
  assert.equal(expectedRecipientTransfer.length / 2, 86, 'U025 tz1 -> tz4 transfer is 86 bytes');

  assert.equal(payload.reveal.unsigned_hex, expectedReveal, 'reveal bytes match Taquito forge');
  assert.equal(payload.transfer.unsigned_hex, expectedTransfer, 'transfer bytes match Taquito forge');
  assert.equal(
    payload.recipient_transfer_hex,
    expectedRecipientTransfer,
    'recipient transfer bytes match Taquito forge'
  );
  assert.deepEqual(await forger.parse(payload.reveal.unsigned_hex), revealOperation);
  assert.deepEqual(await forger.parse(payload.transfer.unsigned_hex), transferOperation);
  assert.deepEqual(await forger.parse(payload.recipient_transfer_hex), recipientTransferOperation);

  // Empirical Taquito finding: LocalForger(PsUshuai9) silently forges a proof-less tz4 reveal (110 bytes, 0x00 flag).
  const prooflessReveal = {
    branch: synthetic.branch,
    contents: [
      {
        kind: 'reveal',
        source,
        fee: synthetic.transaction.fee,
        counter: '1',
        gas_limit: synthetic.transaction.gas_limit,
        storage_limit: synthetic.transaction.storage_limit,
        public_key: blpk
      }
    ]
  };
  const prooflessRevealHex = await forger.forge(prooflessReveal);
  assert.equal(prooflessRevealHex.length / 2, 110, 'proof-less tz4 reveal is 110 bytes');
  assert.ok(prooflessRevealHex.endsWith('00'), 'proof-less tz4 reveal encodes absent-proof flag 0x00');

  // Positive verification checks: outer operation signatures (SIGN_DST) and reveal PoP (POP_DST).
  assert.equal(
    verifySignature(expectedReveal, blpk, payload.reveal.signature, managerWatermark),
    true,
    'Taquito verifies tz4 reveal BLsig'
  );
  assert.equal(
    verifySignature(primaryPublic, blpk, payload.reveal.proof, undefined, true),
    true,
    'Taquito verifies tz4 reveal proof of possession (POP_DST)'
  );
  assert.equal(
    verifySignature(expectedTransfer, blpk, payload.transfer.signature, managerWatermark),
    true,
    'Taquito verifies tz4 transfer BLsig'
  );

  // Negative & tamper controls returning false from verifySignature.
  const changedRevealPk = await forger.forge({
    ...revealOperation,
    contents: [{ ...revealOperation.contents[0], public_key: otherBlpk }]
  });
  const changedAmount = await forger.forge({
    ...transferOperation,
    contents: [{ ...transferContent, amount: (BigInt(transferContent.amount) + 1n).toString() }]
  });
  const explicitUnit = `${expectedTransfer.slice(0, -2)}ff0000000002030b`;

  const falseChecks = {
    reveal_wrong_watermark_02: [expectedReveal, blpk, payload.reveal.signature, Uint8Array.of(0x02)],
    reveal_wrong_watermark_05: [expectedReveal, blpk, payload.reveal.signature, Uint8Array.of(0x05)],
    reveal_missing_watermark: [expectedReveal, blpk, payload.reveal.signature, undefined],
    reveal_cross_key_blpk: [expectedReveal, otherBlpk, payload.reveal.signature, managerWatermark],
    reveal_changed_public_key: [changedRevealPk, blpk, payload.reveal.signature, managerWatermark],
    pop_under_sig_domain: [primaryPublic, blpk, payload.reveal.proof, undefined, false],
    pop_with_manager_watermark: [primaryPublic, blpk, payload.reveal.proof, managerWatermark, true],
    pop_cross_key_blpk: [primaryPublic, otherBlpk, payload.reveal.proof, undefined, true],
    sig_used_as_pop: [primaryPublic, blpk, payload.reveal.signature, undefined, true],
    transfer_wrong_watermark_02: [expectedTransfer, blpk, payload.transfer.signature, Uint8Array.of(0x02)],
    transfer_wrong_watermark_05: [expectedTransfer, blpk, payload.transfer.signature, Uint8Array.of(0x05)],
    transfer_missing_watermark: [expectedTransfer, blpk, payload.transfer.signature, undefined],
    transfer_cross_key_blpk: [expectedTransfer, otherBlpk, payload.transfer.signature, managerWatermark],
    transfer_changed_amount: [changedAmount, blpk, payload.transfer.signature, managerWatermark],
    transfer_explicit_default_unit: [explicitUnit, blpk, payload.transfer.signature, managerWatermark]
  };
  for (const [name, args] of Object.entries(falseChecks)) {
    assert.equal(verifySignature(...args), false, name);
  }

  // Corrupted Base58Check prefix and checksum controls.
  const asigReencoded = b58Encode(transferRawSig, PrefixV2.GenericAggregateSignature);
  const corruptedPrefixChecks = {
    asig_prefix_rejected_as_blsig: () =>
      b58DecodeAndCheckPrefix(asigReencoded, [PrefixV2.BLS12_381Signature]),
    asig_prefix_rejected_by_verify_signature: () =>
      verifySignature(expectedTransfer, blpk, asigReencoded, managerWatermark),
    corrupted_blsig_checksum: () =>
      verifySignature(expectedTransfer, blpk, mutateTail(payload.transfer.signature), managerWatermark),
    corrupted_pop_checksum: () =>
      verifySignature(primaryPublic, blpk, mutateTail(payload.reveal.proof), undefined, true),
    corrupted_blpk_checksum: () =>
      verifySignature(expectedTransfer, mutateTail(blpk), payload.transfer.signature, managerWatermark)
  };
  for (const [name, check] of Object.entries(corruptedPrefixChecks)) {
    assert.throws(check, name);
  }

  console.log(
    JSON.stringify({
      taquito: VERSION,
      protocol: ProtocolsHash.PsUshuai9,
      tz4: source,
      blpk,
      other_blpk: otherBlpk,
      watermark_hex: '03',
      reveal_unsigned_hex: expectedReveal,
      reveal_proof: payload.reveal.proof,
      reveal_signature: payload.reveal.signature,
      transfer_unsigned_hex: expectedTransfer,
      transfer_signature: payload.transfer.signature,
      recipient_transfer_hex: expectedRecipientTransfer,
      taquito_forges_proofless_tz4_reveal_bytes: prooflessRevealHex.length / 2,
      taquito_verified: true,
      taquito_rejected: Object.keys(falseChecks),
      prefix_and_checksum_rejected: Object.keys(corruptedPrefixChecks)
    })
  );
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
