# Native Tezos tz4 reveal, PoP, and transfer exit with retained BLS12-381 shares

The setup process generates two independent synthetic two-of-three trusted-dealer BLS12-381 keys over `blst 0.3.17` (a primary `tz4` key and a secondary key for cross-key refusal checks). It writes only the user shares (device `1` and recovery `3`), compressed 48-byte G1 public keys, and derived `tz4` address, then exits without writing any service share (`2`). The runner deletes the setup directory before launching the signer. [Issue #27](https://github.com/dvkam/kukai/issues/27) · [tz4 admission vs deferral report](../tz4-admission.md)

A fresh signer process starts with an empty environment and a private working directory containing only the retained `device` and `recovery` share files, the pinned 48-byte compressed G1 public key, and the pinned `tz4` address. It checks participant indices `1` and `3`, the two-of-three threshold, the common compressed public key, and the derived `tz4` address. It combines partial signatures via Lagrange interpolation in G2 and independently reconstructs the 32-byte scalar in memory, asserting byte-for-byte agreement between threshold and reconstructed signatures as well as a little-endian `BLsk` round-trip (without emitting secret material). It forges and signs two synthetic U025 operations using the fake branch from the Ushuaia codec comparison, plus an unsigned `tz1 -> tz4` recipient transfer:

- A `tz4` reveal with proof (`counter: 1`, `fee: 500` mutez, `gas_limit: 1500`, `storage_limit: 0`, `public_key: BLpk...`, present proof flag `0xff` + 96-byte `BLsig` PoP under `BLS_POP_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_`, 210 bytes).
- A `tz4` -> `tz1` transfer (`counter: 2`, `fee: 500` mutez, `gas_limit: 1500`, `storage_limit: 0`, `amount: 1000000` mutez, absent parameters `0x00`, 86 bytes).
- A `tz1` -> `tz4` recipient transfer (`counter: 1`, 86 bytes) verifying `tz4` address recognition remains independent of owned-account admission.

Each outer signature is produced over raw `[0x03 || unsigned operation bytes]` under `BLS_SIG_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_`, verified with `blst 0.3.17`, and emitted as Base58Check `BLsig`. [Ushuaia codec comparison](../../tezos-encoding/README.md) · [Rust dependency lock](../Cargo.lock)

Taquito 25.1.1 independently derives `BLpk` and `tz4` from the pinned 48-byte compressed G1 key, forges all three U025 operations, checks them byte for byte against the signer output, parses them back to the exact JSON, confirms `LocalForger(PsUshuai9)` silently forges a 110-byte proof-less `tz4` reveal, and verifies both outer `BLsig` signatures (with watermark `0x03`) and the reveal proof of possession (`pop = true`, no watermark). It verifies 15 negative controls (wrong watermarks `0x02` and `0x05`, missing watermark, cross-domain `POP_DST`/`SIGN_DST` swaps, PoP with watermark, cross-key `BLpk`, changed reveal public key, changed transfer amount, explicit default `Unit` parameters) and 5 prefix/checksum controls (`asig` re-encoding rejected by both `BLsig`-only decoding and `verifySignature`, corrupted `BLsig`/`proof`/`BLpk` checksums). The runner also verifies 9 signer refusal cases (device-only, recovery-only, swapped roles, duplicated device share, wrong public key, wrong `tz4` address, other-key recovery share, truncated recovery share, extra CLI argument). [Wallet dependency lock](../../../package-lock.json)

This replay uses a trusted-dealer Shamir split and verifies offline exit and chain-native signing compatibility on synthetic bytes. It makes no network requests and broadcasts nothing. Dealerless DKG, live Tezos reveal execution, physical-device execution, browser WASM measurements, and independent cryptographic review remain outside this replay. Issues #16 and #27 and gate G3 remain open.

## Replay on Linux

Use Node 24.22.1, Python 3.12, and Rust 1.100.0. Install the lockfile dependencies and build the binaries before creating the private network namespace.

```sh
HUSKY=0 npm ci --no-audit --no-fund
cargo +1.100.0 build --locked --example exit_tz4_fixture --example exit_tz4_transfer \
  --manifest-path experiments/tz4-screen/Cargo.toml
parent_net=$(stat -Lc %i /proc/self/ns/net)
unshare --user --map-root-user --net -- python3 experiments/tz4-screen/exit/check_tz4.py \
  experiments/tz4-screen/target/debug/examples "$(command -v node)" --parent-net-inode "$parent_net"
```

The runner requires a different network namespace inode, loopback as the sole interface, and no external IPv4 route. Use `--unisolated-smoke` instead of `--parent-net-inode "$parent_net"` on hosts without unprivileged user namespaces.
