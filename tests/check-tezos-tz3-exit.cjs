const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { createRequire } = require('node:module');
const { LocalForger, ProtocolsHash, VERSION } = require('@taquito/local-forging');
const reference = require('../experiments/tezos-encoding/references.json');
const synthetic = require('../experiments/tezos-encoding/synthetic.json');

// Resolve the utils used by this forger. The wallet lock also includes older releases.
const requireForger = createRequire(require.resolve('@taquito/local-forging'));
const { b58Encode, b58DecodeAndCheckPrefix, getPkhfromPk, PrefixV2, verifySignature, VERSION: utilsVersion } =
  requireForger('@taquito/utils');

const forger = new LocalForger(ProtocolsHash.PsUshuai9);
const managerWatermark = Uint8Array.of(0x03);
const P256_ORDER = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551n;
const P256_HALF_ORDER = P256_ORDER >> 1n;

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

function isCanonicalLowS(rawSig) {
  const s = bytesToBigInt(rawSig.subarray(32, 64));
  return s >= 1n && s <= P256_HALF_ORDER;
}

function assertCanonicalLowS(rawSig, label) {
  assert.equal(isCanonicalLowS(rawSig), true, `${label} must be canonical low-S`);
}

function malleateHighS(rawSig) {
  const s = bytesToBigInt(rawSig.subarray(32, 64));
  assert.equal(s >= 1n && s <= P256_HALF_ORDER, true, 'input signature must be low-S');
  const highS = P256_ORDER - s;
  assert.equal(highS > P256_HALF_ORDER, true, 'malleated s must be high-S');
  const out = new Uint8Array(64);
  out.set(rawSig.subarray(0, 32), 0);
  out.set(bigIntToBytes32(highS), 32);
  return out;
}

async function main() {
  assert.deepEqual(VERSION, reference.taquito);
  assert.deepEqual(utilsVersion, reference.taquito);

  const account = readFileSync(process.argv[2]);
  assert.equal(account.length, 33, 'pinned compressed P-256 public key length');
  const publicKey = b58Encode(account, PrefixV2.P256PublicKey);
  assert.equal(publicKey.startsWith('p2pk'), true);
  assert.equal(publicKey.length, 55);
  const source = getPkhfromPk(publicKey);
  assert.equal(source.startsWith('tz3'), true);
  assert.equal(source.length, 36);

  const destination = synthetic.destinations.tz1.destination;
  const altDestination = 'tz1Mk7tsCHsJdcDMxR7StU7EWSmqSh8hdcEP';
  assert.notEqual(source, destination);
  assert.notEqual(destination, altDestination);

  const reveal = {
    kind: 'reveal',
    source,
    fee: synthetic.transaction.fee,
    counter: '1',
    gas_limit: synthetic.transaction.gas_limit,
    storage_limit: synthetic.transaction.storage_limit,
    public_key: publicKey
  };
  const revealOperation = { branch: synthetic.branch, contents: [reveal] };
  const expectedReveal = await forger.forge(revealOperation);
  assert.equal(expectedReveal.length, 95 * 2, 'U025 tz3 reveal must be 95 bytes');

  const transfer = {
    ...synthetic.transaction,
    source,
    counter: '2',
    destination
  };
  const transferOperation = { branch: synthetic.branch, contents: [transfer] };
  const expectedTransfer = await forger.forge(transferOperation);
  assert.equal(expectedTransfer.length, 86 * 2, 'U025 tz3 transfer must be 86 bytes');

  const rows = readFileSync(0, 'utf8').split('\n');
  assert.equal(rows.length, 5, 'signer outputs reveal hex/p2sig and transfer hex/p2sig');
  const [revealHex, revealSig, transferHex, transferSig, end] = rows;
  assert.equal(end, '', 'signer terminates its output with a newline');
  assert.equal(revealHex, expectedReveal, 'reveal bytes must match independently forged bytes');
  assert.equal(transferHex, expectedTransfer, 'transfer bytes must match independently forged bytes');
  assert.deepEqual(await forger.parse(revealHex), revealOperation);
  assert.deepEqual(await forger.parse(transferHex), transferOperation);

  const [rawRevealSig, revealPrefix] = b58DecodeAndCheckPrefix(revealSig, [PrefixV2.P256Signature]);
  assert.equal(revealPrefix, PrefixV2.P256Signature);
  assert.equal(rawRevealSig.length, 64);
  assertCanonicalLowS(rawRevealSig, 'reveal p2sig');

  const [rawTransferSig, transferPrefix] = b58DecodeAndCheckPrefix(transferSig, [PrefixV2.P256Signature]);
  assert.equal(transferPrefix, PrefixV2.P256Signature);
  assert.equal(rawTransferSig.length, 64);
  assertCanonicalLowS(rawTransferSig, 'transfer p2sig');

  assert.equal(verifySignature(expectedReveal, publicKey, revealSig, managerWatermark), true, 'Taquito verifies reveal p2sig');
  assert.equal(verifySignature(expectedTransfer, publicKey, transferSig, managerWatermark), true, 'Taquito verifies transfer p2sig');

  // Distinct valid P-256 public key (generator G) for cross-key rejection.
  const otherPkBytes = Buffer.from('036b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296', 'hex');
  const otherPublicKey = b58Encode(otherPkBytes, PrefixV2.P256PublicKey);
  assert.notEqual(otherPublicKey, publicKey);

  const changedAmount = await forger.forge({
    ...transferOperation,
    contents: [{ ...transfer, amount: (BigInt(transfer.amount) + 1n).toString() }]
  });
  const changedCounter = await forger.forge({
    ...transferOperation,
    contents: [{ ...transfer, counter: '3' }]
  });
  const changedDestination = await forger.forge({
    ...transferOperation,
    contents: [{ ...transfer, destination: altDestination }]
  });
  // Preserve distinct bytes for explicit default Unit parameters (Taquito normalizes them on forge).
  const explicitUnit = `${expectedTransfer.slice(0, -2)}ff0000000002030b`;
  const flippedReveal = `${(parseInt(expectedReveal.slice(0, 2), 16) ^ 0x01).toString(16).padStart(2, '0')}${expectedReveal.slice(2)}`;
  const highSTransferRaw = malleateHighS(rawTransferSig);
  const highSRevealRaw = malleateHighS(rawRevealSig);
  assert.equal(isCanonicalLowS(highSTransferRaw), false, 'malleated transfer must fail canonical low-S guard');
  assert.equal(isCanonicalLowS(highSRevealRaw), false, 'malleated reveal must fail canonical low-S guard');
  const highSTransferSig = b58Encode(highSTransferRaw, PrefixV2.P256Signature);
  const highSRevealSig = b58Encode(highSRevealRaw, PrefixV2.P256Signature);

  const checks = {
    changed_amount: [changedAmount, publicKey, transferSig, managerWatermark],
    changed_counter: [changedCounter, publicKey, transferSig, managerWatermark],
    changed_destination: [changedDestination, publicKey, transferSig, managerWatermark],
    explicit_default_unit: [explicitUnit, publicKey, transferSig, managerWatermark],
    wrong_watermark_02: [expectedTransfer, publicKey, transferSig, Uint8Array.of(0x02)],
    wrong_watermark_05: [expectedTransfer, publicKey, transferSig, Uint8Array.of(0x05)],
    missing_watermark: [expectedTransfer, publicKey, transferSig, undefined],
    wrong_public_key: [expectedTransfer, otherPublicKey, transferSig, managerWatermark],
    reveal_wrong_watermark: [expectedReveal, publicKey, revealSig, Uint8Array.of(0x02)],
    reveal_missing_watermark: [expectedReveal, publicKey, revealSig, undefined],
    reveal_flipped_byte: [flippedReveal, publicKey, revealSig, managerWatermark]
  };
  for (const [name, [bytes, key, sig, watermark]] of Object.entries(checks)) {
    assert.equal(verifySignature(bytes, key, sig, watermark), false, `${name} must be rejected by Taquito`);
  }

  // Empirical finding: Taquito 25.1.1 calls @noble/curves nist.p256.verify without { lowS: true },
  // so it accepts malleable high-S (r, n - s) signatures on P-256 unless callers enforce low-S explicitly.
  const taquitoAcceptsHighSTransfer = verifySignature(expectedTransfer, publicKey, highSTransferSig, managerWatermark);
  const taquitoAcceptsHighSReveal = verifySignature(expectedReveal, publicKey, highSRevealSig, managerWatermark);
  assert.equal(taquitoAcceptsHighSTransfer, true, 'expected Taquito 25.1.1 nist.p256.verify to accept high-S transfer');
  assert.equal(taquitoAcceptsHighSReveal, true, 'expected Taquito 25.1.1 nist.p256.verify to accept high-S reveal');

  // Corrupted prefix and checksum rejections.
  const corruptedChecksum = `${transferSig.slice(0, -1)}${transferSig.endsWith('1') ? '2' : '1'}`;
  const edsigEncoded = b58Encode(rawTransferSig, PrefixV2.Ed25519Signature);
  const spsigEncoded = b58Encode(rawTransferSig, PrefixV2.Secp256k1Signature);
  const genericEncoded = b58Encode(rawTransferSig, PrefixV2.GenericSignature);
  const prefixRejections = {
    corrupted_checksum: corruptedChecksum,
    edsig_prefix: edsigEncoded,
    spsig1_prefix: spsigEncoded,
    generic_sig_prefix: genericEncoded
  };
  for (const [name, badSig] of Object.entries(prefixRejections)) {
    assert.throws(
      () => b58DecodeAndCheckPrefix(badSig, [PrefixV2.P256Signature]),
      `${name} must fail P256Signature prefix/checksum decoding`
    );
  }

  console.log(JSON.stringify({
    taquito: VERSION,
    protocol: ProtocolsHash.PsUshuai9,
    source,
    public_key: publicKey,
    reveal_bytes: expectedReveal.length / 2,
    transfer_bytes: expectedTransfer.length / 2,
    watermark_hex: '03',
    reveal_signature: revealSig,
    transfer_signature: transferSig,
    taquito_verified: true,
    taquito_p256_accepts_high_s: taquitoAcceptsHighSTransfer && taquitoAcceptsHighSReveal,
    canonical_low_s_rejected: ['high_s_transfer', 'high_s_reveal'],
    taquito_rejected: Object.keys(checks),
    prefix_checksum_rejected: Object.keys(prefixRejections)
  }));
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
