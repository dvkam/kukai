const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { resolve } = require('node:path');
const { test } = require('node:test');
const { LocalForger, ProtocolsHash } = require('@taquito/local-forging');
const vectors = require('../experiments/services-comparison/vectors.json');
const synthetic = require('../experiments/tezos-encoding/synthetic.json');

const cliPath = resolve(
  process.argv[2] || 'experiments/services-comparison/rust/target/debug/examples/tezos_codec_cli'
);
const forger = new LocalForger(ProtocolsHash.PsUshuai9);

function runCli(args) {
  return execFileSync(cliPath, args, { encoding: 'utf8', timeout: 15_000 }).trim();
}

for (const entry of vectors.tezos_encoding_vectors) {
  test(`Rust codec agrees byte-for-byte with Taquito 25.1.1 U025 on ${entry.name}`, async () => {
    const op = entry.operation;
    const taquitoContent =
      op.kind === 'transaction'
        ? {
            kind: 'transaction',
            source: op.source,
            fee: op.fee,
            counter: op.counter,
            gas_limit: op.gas_limit,
            storage_limit: op.storage_limit,
            amount: op.amount,
            destination: op.destination
          }
        : {
            kind: 'reveal',
            source: op.source,
            fee: op.fee,
            counter: op.counter,
            gas_limit: op.gas_limit,
            storage_limit: op.storage_limit,
            public_key: op.public_key,
            ...(op.proof ? { proof: op.proof } : {})
          };
    const taquitoOp = { branch: op.branch, contents: [taquitoContent] };

    const taquitoHex = await forger.forge(taquitoOp);
    const rustHex =
      op.kind === 'transaction'
        ? runCli([
            'encode-tx',
            op.branch,
            op.source,
            op.fee,
            op.counter,
            op.gas_limit,
            op.storage_limit,
            op.amount,
            op.destination
          ])
        : runCli([
            'encode-reveal',
            op.branch,
            op.source,
            op.fee,
            op.counter,
            op.gas_limit,
            op.storage_limit,
            op.public_key,
            ...(op.proof ? [op.proof] : [])
          ]);

    assert.equal(rustHex, entry.expected_hex, `${entry.name}: Rust vs expected_hex`);
    assert.equal(taquitoHex, entry.expected_hex, `${entry.name}: Taquito vs expected_hex`);
    assert.equal(rustHex, taquitoHex, `${entry.name}: Rust vs Taquito`);

    const decoded = JSON.parse(runCli(['decode', rustHex]));
    const parsedByTaquito = await forger.parse(rustHex);
    assert.equal(decoded.branch, parsedByTaquito.branch);
    assert.equal(decoded.kind, parsedByTaquito.contents[0].kind);
    assert.equal(decoded.source, parsedByTaquito.contents[0].source);
  });
}

test('Rust strict decoder rejects explicit default Unit parameters that Taquito normalizes', async () => {
  const transferHex = synthetic.destinations.tz1.expected;
  const explicitUnitHex = `${transferHex.slice(0, -2)}ff0000000002030b`;
  const parsed = await forger.parse(explicitUnitHex);
  assert.equal(await forger.forge(parsed), transferHex);
  assert.throws(() => runCli(['decode', explicitUnitHex]), /NonCanonicalDefaultUnitParameters/);
});
