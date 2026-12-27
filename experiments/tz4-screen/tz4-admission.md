# Tezos tz4 BLS12-381 admission vs deferral evidence

This experiment supplies incremental compatibility, proof-of-possession, rogue-key resistance, negative-control, recovery, and offline-exit evidence for [P3-04 (issue #27)](https://github.com/dvkam/kukai/issues/27) under [DEC-019 and DEC-027](../../docs/program/program-plan-v0.5.1.md#2-decision-log). The accountable owner is `dvkam`. Independent specialist review and owner admission or deferral are not claimed; P2-05, P3-04, Q-28, and G3 remain open.

## Recommendation: Defer owned `tz4` accounts

> **Owner decision, 26 December 2026:** owned tz4 accounts are not deferred. The recommendation below is kept as the record of this experiment. See the [decision record](../../docs/program/decisions.md).

**Defer owned `tz4` accounts** while keeping `tz4` address recognition, `tz4` recipient transfers, and protocol capability checks in scope and independent of owned-account admission.

- [P2-05 (issue #16)](https://github.com/dvkam/kukai/issues/16) has not selected a vetted, license-clear, Octez-compatible dealerless threshold BLS DKG candidate. All three surveyed candidates (`threshold_crypto 0.4.0`, Celo threshold BLS, and ZenGo `multi-party-bls`) retain compatibility, DKG, license, or audit gaps; see [P2-05 candidate screen](README.md).
- The threshold signing and reconstruction harness below uses a **trusted-dealer** 2-of-3 Shamir split over `blst 0.3.17` to isolate Tezos BLS12-381 MinPk encoding, proof-of-possession, and exit mechanics. It is **not** a dealerless DKG protocol and does not provide complaint handling, proactive refresh, or lost-share repair.
- Per [DEC-019](../../docs/program/program-plan-v0.5.1.md#2-decision-log) and P3-04, deferral of optional owned `tz4` accounts does not block the required minimum curves (`Ed25519` for `tz1`/Solana and `secp256k1` for Ethereum/Base).

## What was tested

The experiment pins `blst` 0.3.17, `blake2` 0.10.6, `bs58` 0.5.1, `threshold_crypto` 0.4.0 (dev-only), and Taquito 25.1.1 (`@taquito/local-forging`, `@taquito/signer`, and `@taquito/utils`, source revision `1cc2663cf397066ce46065a2595aaeaf41c42552`). Lockfile SHA-256: `8dff65be923fde9ee6e247373d84896038acad2fad7dff0dacfbebccd83139b6`.

| Area | Cases verified | Status |
| --- | --- | --- |
| Encoding & `BLsk` byte order | Compressed 48-byte G1 key -> `BLpk`, `Blake2b-160` -> `tz4`, 96-byte G2 signature -> `BLsig`, 32-byte little-endian scalar -> `BLsk`; byte-for-byte agreement between Rust (`blst` 0.3.17) and Taquito 25.1.1. | Passed |
| Forging & parsing | Synthetic U025 `tz4` reveal-with-proof (210 bytes, `counter: 1`, present proof flag `0xff` + 96-byte `BLsig`), `tz4 -> tz1` transfer (86 bytes, `counter: 2`), and independent `tz1 -> tz4` recipient transfer (86 bytes); Rust-forged bytes match Taquito `LocalForger(PsUshuai9)` byte for byte and parse back to the exact JSON. | Passed |
| Threshold signing & PoP (trusted-dealer reference) | All three 2-of-3 quorums (`{device, service}`, `{device, recovery}`, `{service, recovery}`) produce byte-identical `BLsig` values matching the reconstructed full key for both reveal proof of possession (`POP_DST`) and operation signatures (`SIGN_DST`, watermark `0x03`, raw unsigned bytes). Single-share partials fail verification. | Passed (trusted-dealer arithmetic only) |
| Rogue-key attack & PoP resistance | Without PoP, an attacker choosing `sk_2` and publishing `pk_rogue = [sk_2] G1 - pk_1` forges valid `SIGN_DST` signatures under `pk_1 + pk_rogue` without `sk_1`. Enforcing `POP_DST` rejects `pk_rogue` (`sk_2`'s PoP, `pk_1`'s PoP, and `SIGN_DST` signatures over `pk_rogue` all fail). `check_tz4_reveal` in this experiment refuses a reveal without a proof or with a wrong-domain proof, even when its operation signature is valid. It follows the Octez rules but is not Octez code; no node was run. | Passed |
| Negative & tamper controls | Wrong watermarks (`0x02`, `0x05`), missing watermark, Blake2b-256 pre-hashed operation, cross-domain confusion (`POP_DST` vs `SIGN_DST`), cross-key `BLpk`, tampered reveal `public_key` / `proof` / transfer `amount` / explicit default `Unit`, `asig` prefix substitution, corrupted Base58Check checksums, mixed shares from distinct keys, and `threshold_crypto 0.4.0` domain rejection. | Passed |
| Recovery & compromise boundary | Serializing only `{device, recovery}` shares and restoring in memory signs a new transfer and reconstructs `BLsk` without the service share. Restoring does not invalidate retained/stolen shares (`{device, service}` reconstructs the same scalar), so stolen shares require on-chain migration. | Passed |
| Offline independent exit | Fresh process in a private Linux network namespace (`lo` only, unreachable external IPv4 route) combines `{device, recovery}` shares, verifies `BLsk` round-trip in memory, signs reveal + PoP + transfer, and passes Taquito 25.1.1 verification plus 9 signer refusal cases. | Passed · [Exit replay](exit/tz4.md) |

## Empirical verifier and encoding findings

1. **Taquito 25.1.1 `LocalForger(PsUshuai9)` silently forges proof-less `tz4` reveals:** omitting `proof` produces a 110-byte operation ending in `0x00` (absent proof flag), even though Octez U025 validation rejects any BLS reveal missing `proof`. Any wallet or signer must enforce `proof` presence and `POP_DST` validity before signing or broadcasting a `tz4` reveal.
2. **Tezos `tz4` operations are NOT Blake2b-256 pre-hashed:** unlike `tz1`/`tz2`/`tz3`, Octez and Taquito 25.1.1 pass `[0x03 || unsigned_operation_bytes]` directly to BLS12-381 `hash_to_curve` under `BLS_SIG_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_`. Signing `Blake2b-256(0x03 || unsigned_operation_bytes)` fails verification.
3. **`BLsk` uses little-endian scalar bytes:** Octez and `@taquito/signer` store the 32-byte BLS12-381 secret scalar in little-endian order inside `BLsk` (reversing to big-endian for `blst::min_pk::SecretKey::from_bytes` and `@noble/curves`). Exporting raw big-endian `blst` scalar bytes as `BLsk` yields a different `BLpk` and `tz4`.
4. **Taquito 25.1.1 rejects `asig` prefix on `BLpk`:** unlike `tz2` (`spsig` vs `edsig`/`p2sig`), Taquito's `verifySignature` throws `InvalidSignatureError` when given an `asig`-prefixed 96-byte signature for a `BLpk` key.
5. **`threshold_crypto 0.4.0` remains incompatible with Octez U025:** its default ChaCha/SHA3-256 message mapping fails both `SIGN_DST` and `POP_DST` verification in `blst 0.3.17`.

## Replay commands

Native P2-05 candidate screen and P3-04 admission/deferral suite:

```sh
cargo +1.100.0 fmt --manifest-path experiments/tz4-screen/Cargo.toml -- --check
cargo +1.100.0 clippy --manifest-path experiments/tz4-screen/Cargo.toml --locked --all-targets -- -D warnings
cargo +1.100.0 test --manifest-path experiments/tz4-screen/Cargo.toml --locked -- --nocapture
```

Offline private-network-namespace exit with Taquito 25.1.1 verification: see [Tezos tz4 exit replay](exit/tz4.md).

## Remaining P3-04 / G3 gaps (Unrun or Deferred)

- Selection and funding of a license-clear, Octez-MinPk-compatible **dealerless** threshold BLS DKG implementation in [P2-05 (issue #16)](https://github.com/dvkam/kukai/issues/16).
- Dealerless DKG complaint handling, proactive share refresh, membership resharing, and lost-share repair.
- Physical iPhone execution and browser WASM latency measurements for BLS12-381 keygen, reveal PoP, and signing.
- Live Octez sandbox/testnet `tz4` reveal-with-proof and transfer broadcast, counter/branch handling, and protocol capability checks.
- Funded independent specialist review (BLS specialist, Tezos engineer, independent reviewer) and final owner (`dvkam`) admit or defer decision for P2-05, P3-04, Q-28, and G3.
