# Tezos tz2 secp256k1 admission evidence

This experiment supplies incremental compatibility, negative-control, recovery and independent-exit evidence for [P3-02 (issue #25)](https://github.com/dvkam/kukai/issues/25) under [DEC-019 and DEC-027](../../docs/program/program-plan-v0.5.1.md#2-decision-log). The accountable owner is `dvkam`. Independent specialist review and owner admission or deferral are not claimed; P3-02 and G3 remain open.

## What was tested

The experiment pins `cggmp24` 0.7.0 (without the unsafe raw-hash feature or HD derivation), `blake2` 0.10.6, `k256` 0.13.4, `tezos_crypto_rs` 0.6.0, and Taquito 25.1.1 (`@taquito/local-forging` and `@taquito/utils`, source revision `1cc2663cf397066ce46065a2595aaeaf41c42552`). Lockfile SHA-256: `785a9c078e75e7a5f3d78f7f30d99329dd54ad16cf336a5dc1bd31b77056b1eb`.

Every test uses a dedicated 2-of-3 Tezos `tz2` secp256k1 key generated independently from a separate 2-of-3 EVM secp256k1 key. Threshold signing hashes the full watermarked operation through `DataToSign::from_different_digest` with `Blake2b<U32>` over `0x03 || unsigned_bytes`.

| Area | Cases verified | Status |
| --- | --- | --- |
| Key separation & encoding | Separate Tezos `tz2` and EVM DKGs; compressed 33-byte key -> `sppk`, `Blake2b-160` -> `tz2`, 64-byte `(r \|\| s)` -> `spsig1`; byte-for-byte agreement between `tezos_crypto_rs` 0.6.0 and Taquito 25.1.1. | Passed |
| Forging & parsing | Synthetic U025 `tz2` reveal (95 bytes, `counter: 1`, absent proof flag `0x00`) and `tz2` -> `tz1` transfer (86 bytes, `counter: 2`, absent parameters `0x00`); Rust-forged bytes match Taquito `LocalForger(PsUshuai9)` byte for byte and parse back to the exact JSON. | Passed |
| Threshold signing (no service) | Device (`0`) and recovery (`2`) shares threshold-sign both reveal and transfer after service share (`1`) removal; single-participant signing returns an error. | Passed |
| Low-S normalization | Every CGGMP24 threshold signature and `k256` exit signature satisfies `1 <= s <= n/2`. Malleable high-S `(r, n - s)` is rejected by explicit low-S check, `k256` 0.13.4, and Taquito 25.1.1 (`@noble/curves`). | Passed (see verifier note below) |
| Negative & tamper controls | Wrong watermarks (`0x02`, `0x05`), missing watermark, high-S `(r, n - s)`, cross-key EVM `sppk` and EVM-signed Tezos bytes, mixed Tezos+EVM shares, `edsig`/`p2sig` prefix substitution (rejected by the `spsig`-only decoder, not by Taquito's `verifySignature`; see below), mutated Base58Check checksums, changed reveal `public_key`, changed transfer `amount`, explicit default `Unit` parameters. | Passed |
| Recovery & compromise-response | Serializing only long-lived `tz2` user shares (no nonces/presignatures) and restoring produces a valid new threshold transfer signature. Restoring does not invalidate the retained original quorum: both reconstruct the same scalar, so stolen shares require on-chain migration. | Passed |
| Offline independent exit | Fresh process in a private Linux network namespace (`lo` only, no external IPv4 route) reconstructs the 32-byte key in memory, signs reveal + transfer, passes Taquito 25.1.1 verification and all 9 signer refusal cases. | Passed · [Exit replay](exit/tz2.md) |

## Empirical verifier finding: `tezos_crypto_rs` 0.6.0 high-S behavior

During testing, `k256` 0.13.4 and Taquito 25.1.1 (`@noble/curves` `secp256k1.verify`, which defaults to `lowS: true`) both **rejected** the malleable high-S counterpart `(r, n - s)` of a valid `tz2` signature, matching Octez: [`Secp256k1.check`](https://gitlab.com/tezos/tezos/-/blob/27dfa2dd809610b9379e6ae9fa87f440c6cf7994/src/lib_crypto/secp256k1.ml) calls `secp256k1_ecdsa_verify` from [`secp256k1-internal` 0.4](https://gitlab.com/nomadic-labs/ocaml-secp256k1-internal/-/tree/v0.4), which returns false for `s > n/2`. However, `tezos_crypto_rs` 0.6.0 (`PublicKeySecp256k1::verify_signature`, backed by pure-Rust `libsecp256k1` 0.7.2) **accepted** the high-S signature. Any Rust verification path for `tz2` must therefore enforce `1 <= s <= n/2` explicitly (or verify with `k256`) rather than relying solely on `tezos_crypto_rs` 0.6.0.

Taquito's `verifySignature` has a gap of its own: it accepts the same 64 bytes under an `edsig`, `p2sig` or `sig` prefix for an `sppk` key, because it picks the curve from the key alone. A caller that needs the prefix to match must decode the signature with `spsig` as the only allowed prefix, as the replay does.

## Replay commands

Native threshold signing, negative controls, recovery and compromise-response:

```sh
cargo +1.100.0 test --release --manifest-path experiments/secp256k1-signing/Cargo.toml --locked --test tz2_admission -- --nocapture
```

Offline private-network-namespace exit with Taquito 25.1.1 verification: see [Tezos tz2 exit replay](exit/tz2.md).

## Remaining P3-02 / G3 evidence (Unrun or Deferred)

- Threshold signing of a `tz2` operation by a fresh offline process. The [offline threshold replay](exit/threshold.md) covers the EVM key only; the `tz2` exit reconstructs the private key.
- Physical iPhone execution and dedicated browser WASM `tz2` latency measurements (the existing Chromium WASM benchmark in [browser/README.md](browser/README.md) measured EVM signing only).
- Authenticated transport, malicious-coordinator handling, presignature service-database durability and memory erasure.
- Live Tezos testnet/mainnet broadcast, reveal execution, fee estimation and protocol constant checks.
- Funded and booked independent cryptographic review of `cggmp24` and the `tz2` signing path, and final owner (`dvkam`) admit or defer decision for P3-02 / G3.
