# Native Tezos tz2 reveal and transfer exit with retained secp256k1 shares

The setup process generates two independent synthetic two-of-three CGGMP24 secp256k1 keys: one dedicated to Tezos `tz2` and a separate key for EVM. It writes only the user shares (device `0` and recovery `2`), compressed 33-byte public keys and derived addresses, then exits without writing either service share (`1`). The runner deletes the setup directory before launching any signer. [Issue #25](https://github.com/dvkam/kukai/issues/25) · [Issue #29](https://github.com/dvkam/kukai/issues/29)

A fresh signer process starts with an empty environment and a private working directory containing only the retained Tezos `tz2` device and recovery packages, the pinned 33-byte compressed public key and the pinned `tz2` address. It checks participant indices `0` and `2`, the two-of-three threshold, the common compressed public key and the derived `tz2` address, then reconstructs the conventional 32-byte secp256k1 private key in memory and imports it into `k256` 0.13.4. It forges and signs two fixed synthetic U025 operations using the fake branch from the Ushuaia codec comparison:

- A `tz2` reveal (`counter: 1`, `fee: 500` mutez, `gas_limit: 1500`, `storage_limit: 0`, `public_key: sppk...`, absent proof flag `0x00`, 95 bytes).
- A `tz2` -> `tz1` transfer (`counter: 2`, `fee: 500` mutez, `gas_limit: 1500`, `storage_limit: 0`, `amount: 1000000` mutez, absent parameters `0x00`, 86 bytes).

Each signature is produced over `Blake2b-256(0x03 || unsigned operation bytes)`, checked for canonical low-S (`1 <= s <= n/2`), verified with both `k256` 0.13.4 and `tezos_crypto_rs` 0.6.0, and emitted as Base58Check `spsig1`. [Ushuaia codec comparison](../../tezos-encoding/README.md) · [Rust dependency lock](../Cargo.lock)

Taquito 25.1.1 independently derives `sppk` and `tz2` from the pinned 33-byte compressed key, confirms the separate EVM key produces a distinct `sppk` and `tz2`, forges both U025 operations, checks them byte for byte against the signer output, parses them back to the exact operation JSON, checks low-S and `spsig1` Base58Check decoding, and verifies both signatures with generic operation watermark `0x03`. It verifies 13 negative controls (wrong watermarks `0x02` and `0x05`, missing watermark, malleable high-S `(r, n - s)`, cross-key EVM `sppk`, changed reveal public key, changed transfer amount, explicit default `Unit` parameters) and 4 prefix/checksum controls (`edsig` and `p2sig` re-encodings rejected when only `spsig` is allowed, corrupted `spsig` and `sppk` checksums). The runner also verifies 9 signer refusal cases (device-only, recovery-only, swapped roles, duplicated device share, wrong public key, wrong `tz2` address, EVM recovery share mixed with Tezos device share, truncated recovery share, extra CLI argument). [Wallet dependency lock](../../../package-lock.json)

This replay verifies offline exit and chain-native signing compatibility on synthetic bytes. It makes no network requests and broadcasts nothing. Live Tezos reveal execution, live branches and counters, fee estimation, physical-device execution, browser WASM tz2 latency and independent cryptographic review remain outside this replay. Issues #25 and #29 and gate G3 remain open.

## Replay on Linux

Use Node 24.22.1, Python 3.12 and Rust 1.100.0. Install the lockfile dependencies and build the binaries before creating the private network namespace.

```sh
HUSKY=0 npm ci --no-audit --no-fund
cargo +1.100.0 build --release --locked --example exit_tz2_fixture --example exit_tz2_transfer \
  --manifest-path experiments/secp256k1-signing/Cargo.toml
parent_net=$(stat -Lc %i /proc/self/ns/net)
unshare --user --map-root-user --net -- python3 experiments/secp256k1-signing/exit/check_tz2.py \
  experiments/secp256k1-signing/target/release/examples "$(command -v node)" --parent-net-inode "$parent_net"
```

The runner requires a different network namespace inode, loopback as the sole interface and no external IPv4 route. Use `--unisolated-smoke` instead of `--parent-net-inode "$parent_net"` on hosts without unprivileged user namespaces.

The recorded private-namespace run of 25 December 2026 with CGGMP24 0.7.0 verified both reveal and transfer signatures, 13 Taquito verification rejections, 4 Base58Check prefix/checksum rejections and 9 signer refusals. [Local namespace output](evidence/tz2-local-namespace.json)
