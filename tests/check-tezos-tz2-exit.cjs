const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { createRequire } = require('node:module');
const { LocalForger, ProtocolsHash, VERSION } = require('@taquito/local-forging');
const { sign } = require('tweetnacl');
const reference = require('../experiments/tezos-encoding/references.json');
const synthetic = require('../experiments/tezos-encoding/synthetic.json');

// Resolve the utils paired with @taquito/local-forging (the lockfile also includes older releases).
const requireForger = createRequire(require.resolve('@taquito/local-forging'));
const { b58Encode, b58DecodeAndCheckPrefix, getPkhfromPk, PrefixV2, verifySignature, VERSION: utilsVersion } =
  requireForger('@taquito/utils');

const forger = new LocalForger(ProtocolsHash.PsUshuai9);
const managerWatermark = Uint8Array.of(0x03);
const SECP256K1_ORDER = 0xfffffffffffffffffffffffffffffffebaaedce6af48a03bbfd25e8cd0364141n;
const SECP256K1_HALF_ORDER = SECP256K1_ORDER >> 1n;

function bytesToBigInt(bytes) {
  let value = 0n;
  for (const byte of bytes) {
    value = (value << 8n) | BigInt(byte);
  }
  return value;
}

function bigIntToBytes32(value) {
  const out = new Uint8Array(32);
  let remaining = value;
  for (let i = 31; i >= 0; i -= 1) {
    out[i] = Number(remaining & 0xffn);
    remaining >>= 8n;
  }
  return out;
}

function mutateTail(encoded) {
  const last = encoded[encoded.length - 1];
  return `${encoded.slice(0, -1)}${last === '1' ? '2' : '1'}`;
}

function buildHighS(rawSignature) {
  const r = rawSignature.slice(0, 32);
  const s = bytesToBigInt(rawSignature.slice(32));
  assert.ok(s > 0n && s <= SECP256K1_HALF_ORDER, 'signature must be canonical low-S');
  const highS = SECP256K1_ORDER - s;
  assert.ok(highS > SECP256K1_HALF_ORDER && highS < SECP256K1_ORDER, 'negated s must be high-S');
  const malleable = new Uint8Array(64);
  malleable.set(r, 0);
  malleable.set(bigIntToBytes32(highS), 32);
  return b58Encode(malleable, PrefixV2.Secp256k1Signature);
}

async function main() {
  assert.deepEqual(VERSION, reference.taquito);
  assert.deepEqual(utilsVersion, reference.taquito);

  const tezosPublic = readFileSync(process.argv[2]);
  const evmPublic = readFileSync(process.argv[3]);
  assert.equal(tezosPublic.length, 33, 'pinned compressed Tezos secp256k1 public key length');
  assert.equal(evmPublic.length, 33, 'separate compressed EVM secp256k1 public key length');
  assert.notEqual(Buffer.compare(tezosPublic, evmPublic), 0, 'Tezos and EVM keys must be distinct');

  const sppk = b58Encode(tezosPublic, PrefixV2.Secp256k1PublicKey);
  const source = getPkhfromPk(sppk);
  assert.ok(sppk.startsWith('sppk'));
  assert.ok(source.startsWith('tz2'));

  const evmSppk = b58Encode(evmPublic, PrefixV2.Secp256k1PublicKey);
  const evmTz2 = getPkhfromPk(evmSppk);
  assert.notEqual(sppk, evmSppk);
  assert.notEqual(source, evmTz2);

  // Public test seed for the synthetic tz1 recipient matching check-tezos-exit.cjs.
  const recipientKey = sign.keyPair.fromSeed(new Uint8Array(32).fill(0xa5)).publicKey;
  const destination = getPkhfromPk(b58Encode(recipientKey, PrefixV2.Ed25519PublicKey));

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
        public_key: sppk
      }
    ]
  };
  const transferContent = { ...synthetic.transaction, source, counter: '2', destination };
  const transferOperation = { branch: synthetic.branch, contents: [transferContent] };

  const expectedReveal = await forger.forge(revealOperation);
  const expectedTransfer = await forger.forge(transferOperation);

  const payload = JSON.parse(readFileSync(0, 'utf8'));
  assert.equal(payload.tz2, source, 'signer tz2 address matches Taquito derivation');
  assert.equal(payload.sppk, sppk, 'signer sppk matches Taquito derivation');
  assert.equal(payload.reveal.unsigned_hex, expectedReveal, 'reveal bytes match Taquito forge');
  assert.equal(payload.transfer.unsigned_hex, expectedTransfer, 'transfer bytes match Taquito forge');
  assert.deepEqual(await forger.parse(payload.reveal.unsigned_hex), revealOperation);
  assert.deepEqual(await forger.parse(payload.transfer.unsigned_hex), transferOperation);

  const [revealRawSig, revealPrefix] = b58DecodeAndCheckPrefix(payload.reveal.signature, [
    PrefixV2.Secp256k1Signature
  ]);
  assert.equal(revealPrefix, PrefixV2.Secp256k1Signature);
  assert.equal(revealRawSig.length, 64);

  const [transferRawSig, transferPrefix] = b58DecodeAndCheckPrefix(payload.transfer.signature, [
    PrefixV2.Secp256k1Signature
  ]);
  assert.equal(transferPrefix, PrefixV2.Secp256k1Signature);
  assert.equal(transferRawSig.length, 64);

  assert.equal(
    verifySignature(expectedReveal, sppk, payload.reveal.signature, managerWatermark),
    true,
    'Taquito verifies tz2 reveal spsig'
  );
  assert.equal(
    verifySignature(expectedTransfer, sppk, payload.transfer.signature, managerWatermark),
    true,
    'Taquito verifies tz2 transfer spsig'
  );

  // Negative & tamper controls returning false from verifySignature.
  const highSReveal = buildHighS(revealRawSig);
  const highSTransfer = buildHighS(transferRawSig);
  const changedRevealPk = await forger.forge({
    ...revealOperation,
    contents: [{ ...revealOperation.contents[0], public_key: evmSppk }]
  });
  const changedAmount = await forger.forge({
    ...transferOperation,
    contents: [{ ...transferContent, amount: (BigInt(transferContent.amount) + 1n).toString() }]
  });
  const explicitUnit = `${expectedTransfer.slice(0, -2)}ff0000000002030b`;

  const falseChecks = {
    reveal_wrong_watermark_02: [expectedReveal, sppk, payload.reveal.signature, Uint8Array.of(0x02)],
    reveal_wrong_watermark_05: [expectedReveal, sppk, payload.reveal.signature, Uint8Array.of(0x05)],
    reveal_missing_watermark: [expectedReveal, sppk, payload.reveal.signature, undefined],
    reveal_high_s_malleable: [expectedReveal, sppk, highSReveal, managerWatermark],
    reveal_cross_key_evm_sppk: [expectedReveal, evmSppk, payload.reveal.signature, managerWatermark],
    reveal_changed_public_key: [changedRevealPk, sppk, payload.reveal.signature, managerWatermark],
    transfer_wrong_watermark_02: [expectedTransfer, sppk, payload.transfer.signature, Uint8Array.of(0x02)],
    transfer_wrong_watermark_05: [expectedTransfer, sppk, payload.transfer.signature, Uint8Array.of(0x05)],
    transfer_missing_watermark: [expectedTransfer, sppk, payload.transfer.signature, undefined],
    transfer_high_s_malleable: [expectedTransfer, sppk, highSTransfer, managerWatermark],
    transfer_cross_key_evm_sppk: [expectedTransfer, evmSppk, payload.transfer.signature, managerWatermark],
    transfer_changed_amount: [changedAmount, sppk, payload.transfer.signature, managerWatermark],
    transfer_explicit_default_unit: [explicitUnit, sppk, payload.transfer.signature, managerWatermark]
  };
  for (const [name, args] of Object.entries(falseChecks)) {
    assert.equal(verifySignature(...args), false, name);
  }

  // Corrupted Base58Check prefix and checksum controls.
  const edsigReencoded = b58Encode(transferRawSig, PrefixV2.Ed25519Signature);
  const p2sigReencoded = b58Encode(transferRawSig, PrefixV2.P256Signature);
  const corruptedPrefixChecks = {
    edsig_prefix_rejected_as_spsig: () =>
      b58DecodeAndCheckPrefix(edsigReencoded, [PrefixV2.Secp256k1Signature]),
    p2sig_prefix_rejected_as_spsig: () =>
      b58DecodeAndCheckPrefix(p2sigReencoded, [PrefixV2.Secp256k1Signature]),
    corrupted_spsig_checksum: () =>
      verifySignature(expectedTransfer, sppk, mutateTail(payload.transfer.signature), managerWatermark),
    corrupted_sppk_checksum: () =>
      verifySignature(expectedTransfer, mutateTail(sppk), payload.transfer.signature, managerWatermark)
  };
  // Only the spsig-only decoder rejects a foreign prefix. verifySignature picks the curve from the key.
  for (const encoded of [edsigReencoded, p2sigReencoded]) {
    assert.equal(verifySignature(expectedTransfer, sppk, encoded, managerWatermark), true);
  }
  for (const [name, check] of Object.entries(corruptedPrefixChecks)) {
    assert.throws(check, name);
  }

  console.log(
    JSON.stringify({
      taquito: VERSION,
      protocol: ProtocolsHash.PsUshuai9,
      tz2: source,
      sppk,
      evm_sppk: evmSppk,
      watermark_hex: '03',
      reveal_unsigned_hex: expectedReveal,
      reveal_signature: payload.reveal.signature,
      transfer_unsigned_hex: expectedTransfer,
      transfer_signature: payload.transfer.signature,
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
