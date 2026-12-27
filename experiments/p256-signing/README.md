# Tezos tz3 (P-256) threshold signing admission experiment

This is test-only native, WASM-check, and offline unilateral-exit work for [issue #26 (P3-03)](https://github.com/dvkam/kukai/issues/26), under [POC-001](../../docs/program/poc-scope.md). The accountable owner is `dvkam`. Independent specialist review and owner acceptance are not claimed.

## Question and scope

Can the pinned CGGMP24 P-256 (`Secp256r1`) implementation generate a dedicated 2-of-3 Tezos `tz3` key, threshold-sign U025 `tz3` reveal and transfer operations without the service share using the Tezos generic watermark (`0x03`), Blake2b-256 hashing, and canonical low-S normalization, verify against independent P-256 and Tezos verifiers, and support user-quorum reconstruction (`p2sk`) and offline service-free unilateral exit?

Participant `0` represents the device, participant `1` the service, and participant `2` the user's recovery share. All parties run in one Linux process through `round-based`'s in-memory simulator, which stands in for authenticated confidential channels and agreed participant identities. No network transport, physical iPhone execution, browser WASM runtime benchmark, or live Tezos RPC broadcast is established here.

## Pinned crates, reviewed assumptions, and advisories

| Crate / package | Pinned version | Role and build verification |
| --- | --- | --- |
| `cggmp24` | `=0.7.0` | Threshold ECDSA over `Secp256r1` (`features = ["std", "backend-num-bigint", "suite-secp256r1", "spof"]`, `default-features = false`). Compiles on Linux `x86_64` and `wasm32-unknown-unknown` under Rust `1.100.0`. |
| `cggmp24-keygen` / `paillier-zk` | `0.7.0` | Pinned in `Cargo.lock`. |
| `blake2` | `=0.10.6` | Blake2b-160 (`tz3` public key hash) and Blake2b-256 (`DataToSign::from_different_digest` over `0x03 \|\| unsigned_bytes`). |
| `p256` | `=0.13.2` | Independent RustCrypto P-256 ECDSA verification, low-S normalization, high-S malleation probe, and exported-scalar exit signing. |
| `bs58` | `=0.5.1` (`check`) | Base58Check encoding/decoding for `tz3`, `p2pk`, `p2sig`, and `p2sk`. |
| `tezos_crypto_rs` (dev) | `=0.6.0` | Independent Tezos-native `PublicKeyP256` / `ContractTz3Hash` / `P256Signature` verification (depends transitively on `p256 0.9.0`). |
| `@taquito/local-forging` & `@taquito/utils` | `25.1.1` (`1cc2663cf397066ce46065a2595aaeaf41c42552`) | Independent U025 (`PsUshuai9`) operation forging, parsing, Base58Check prefix/checksum checks, and `verifySignature` in the offline exit harness. |

Key security assumptions and advisory boundaries carried forward from the [capability survey](../../docs/program/capabilities/README.md):

- **Two critical advisories affect every release before the pinned one.** [GHSA-8rvc-c42h-gjmq](https://github.com/LFDT-Lockness/cggmp21/security/advisories/GHSA-8rvc-c42h-gjmq) (forgeable Ring-Pedersen parameters proof: only 32 of the 128 challenge bits are random) and [GHSA-4rfx-jcfc-7v4p](https://github.com/LFDT-Lockness/cggmp21/security/advisories/GHSA-4rfx-jcfc-7v4p) (a range proof can be skipped during presigning) cover `cggmp24` up to `0.7.0-alpha.4`. Either one lets a single malicious participant, for example the service, rebuild the full private key after one signing. Both were published on 2026-12-03 and are fixed in `cggmp24 0.7.0`. The RustSec database does not list them yet, so `cargo audit` does not report them. Do not go back to an alpha release, and do not use a key or auxiliary data made with one. The results below use honest participants and temporary keys and show compatibility only. The tests for the two faults are in the [secp256k1 experiment](../secp256k1-signing/README.md), not here.
- **RUSTSEC-2025-0128 / CVE-2025-66017** (RUSTSEC-2025-0127 for `cggmp21`; fixed in `0.7.0-alpha.2`): `insecure-assume-preimage-known` (raw-hash signing) and `hd-wallet` are disabled. Signing hashes the full watermarked operation (`0x03 \|\| unsigned_bytes`) via `DataToSign::from_different_digest`.
- **Audit coverage**: The September 2023 Kudelski report covered an older `cggmp21` revision (`d2b8494a...`), not `cggmp24 0.7.0`, its general-threshold (`t < n`) extension, or its P-256 (`Secp256r1`) instantiation.
- **Presignature single-use**: The native suite restores the same stored presignatures twice on `Secp256r1`. `cggmp24 0.7.0` consumes a presignature on use, but a stored copy can still be reused, which needs the test-only feature `insecure-possible-presignature-reuse`. The exit example binaries are compiled with it, because Cargo adds test dependencies to examples, but they do not use it. Reusing one presignature across two Tezos operations produces two valid signatures and algebraically extracts the full P-256 private scalar.
- **Absence of production refresh (L2)**: `cggmp24 0.7.0` ships no production-validated share refresh or membership resharing. Restoring a backup does not invalidate a stolen share.

## Native admission results

Run on Linux `x86_64` with Rust `1.100.0` (`--release --locked --test tz3_admission -- --nocapture`):

| Phase / case | Observed result | Status |
| --- | --- | --- |
| 2-of-3 `Secp256r1` DKG | 10 ms; all three shares agree on the same compressed `p2pk` and `tz3` | Passed |
| Safe-prime generation (3 worker threads, 1536-bit) | 59,923 ms (single host observation, not a percentile or phone benchmark) | Passed |
| Auxiliary protocol | 44,046 ms | Passed |
| Single-share threshold signing (all 3 participants) | Each participant alone returns an error | Passed |
| User-quorum (`device + recovery`, service dropped) U025 `tz3` reveal (95 bytes, counter 1, proof `0x00`) | 3,004 ms; canonical low-S `p2sig` verified by `cggmp24`, `p256 0.13.2`, and `tezos_crypto_rs 0.6.0` | Passed |
| User-quorum U025 `tz3 -> tz1` transfer (86 bytes, counter 2, absent parameters `0x00`) | 3,081 ms; canonical low-S `p2sig` verified by `cggmp24`, `p256 0.13.2`, and `tezos_crypto_rs 0.6.0` | Passed |
| Negative/tamper controls (wrong watermarks `0x00`/`0x01`/`0x02`/`0x05`, missing watermark, changed amount/counter, explicit default `Unit` bytes, flipped reveal byte, distinct P-256 key, wrong Base58Check prefixes `tz1`/`tz2`/`sppk`/`edsig`/`sig`, corrupted checksums) | Rejected across `p256`, `tezos_crypto_rs`, and Base58Check decoders | Passed |
| Presignature generation + deliberate reuse of a stored copy on `Secp256r1` | 3,035 ms; both signatures verify and algebraic recovery extracts the exact P-256 secret scalar | Passed |
| Backup & restore (long-lived key shares only, no nonces/presignatures) | 3,026 ms; restored quorum signs a fresh counter-3 transfer | Passed |
| Compromise-response / L2 unavailability probe | Retained original `device + recovery` quorum still reconstructs the exact same scalar after restore | Passed |
| User-quorum reconstruction & `p2sk` export without service | Reconstructed scalar satisfies `G * secret == shared_public_key`, round-trips as 54-char `p2sk`, and signs reveal & transfer; single, duplicate, and mixed-key shares are rejected | Passed |

## Empirical low-S / high-S verifier finding

Constructing the malleable high-S counterpart `(r, n - s)` from a valid low-S `p2sig` revealed a consistent difference between P-256 and secp256k1 verifiers:

| Verifier | Canonical low-S `(r, s)` | Malleable high-S `(r, n - s)` | Reason |
| --- | --- | --- | --- |
| `p256 0.13.2` (`VerifyingKey::verify_prehash`) | Accepts | **Accepts** | RustCrypto `p256` follows FIPS 186-4 and does not reject high-S by default (unlike `k256 0.13.4`). |
| `tezos_crypto_rs 0.6.0` (`PublicKeyP256::verify_signature`) | Accepts | **Accepts** | Delegates to `p256 0.9.0` without a low-S check. |
| Taquito `25.1.1` (`@taquito/utils` `verifySignature`) | Accepts | **Accepts** | Calls `@noble/curves` `nist.p256.verify(sig, hash, pk)` without `{ lowS: true }` (whereas `secp256k1.verify` defaults to `lowS: true`). |
| Explicit canonical low-S guard (`1 <= s <= n/2`) in `src/tezos.rs` and `check-tezos-tz3-exit.cjs` | Accepts | **Rejects** | Applies to signatures this wallet creates and checks in this experiment. |

Octez also accepts both forms. It calls HACL\* `P256` (`hacl-star 0.7.2`), which only checks `0 < s < n`, and its own signer does not normalize, so about half of its `p2sig` signatures are high-S. Two consequences:

- Do not reject high-S when verifying signatures from other Tezos wallets.
- Low-S output does not make a `tz3` operation non-malleable. Anyone who sees it can submit `(r, n - s)`, which gives the same operation a different hash. Track a pending `tz3` operation by source and counter, not only by hash.

Both `cggmp24` threshold signing and the `p256` exported-scalar exit path normalize to canonical low-S and assert `is_canonical_low_s` before emitting `p2sig`.

## Offline unilateral-exit evidence

`experiments/p256-signing/exit/check_tz3.py` executes in a private Linux network namespace (`lo` only, `ENETUNREACH` on external IPv4):

1. `exit_tz3_fixture prepare` runs 2-of-3 `Secp256r1` DKG for `original` and `different` keys, retains `device`, `recovery`, `account`, and `public` in memory, and deletes the setup directory before signing begins.
2. `exit_tz3_transfer` reconstructs the P-256 scalar from `device + recovery` without the service share, verifies `p2sk` round-trip in memory (never written or printed), and signs both a U025 `tz3` reveal (95 bytes) and a `tz3 -> tz1` transfer (86 bytes) with `0x03` watermark and canonical low-S.
3. `tests/check-tezos-tz3-exit.cjs` (Taquito `25.1.1`, `PsUshuai9`) independently forges and parses both operations byte-for-byte, verifies both `p2sig` signatures, confirms 11 tamper/watermark/cross-key rejections, confirms 4 Base58Check prefix/checksum rejections (`corrupted_checksum`, `edsig`, `spsig1`, generic `sig`; these come from the strict decoder, Taquito's `verifySignature` itself accepts the three wrong prefixes because it picks the curve from the key), and enforces canonical low-S while recording Taquito's high-S acceptance.
4. The exit runner verifies 8 signer refusals without emitting any signature bytes: `extra_argument`, `device_only`, `recovery_only`, `swapped_roles`, `duplicated_device`, `wrong_account`, `foreign_recovery`, and `truncated_recovery`.

## L1 behavior, L2 unavailability, and migration

- **Service-free continuity and exit**: User-quorum (`device + recovery`) threshold signing and independent `p2sk` scalar reconstruction both succeed offline with the service share absent.
- **L1 (the service rejects a stolen device)**: Not tested. The result above also shows its limit: whoever holds the device and recovery shares signs without the service, so L1 cannot stop them.
- **L2 (unavailable safe refresh)**: Because `cggmp24 0.7.0` has no production-validated refresh, restoring a backup does not revoke a compromised share (verified above). Compromise recovery for an owned `tz3` account therefore requires migrating transferable funds and revoking on-chain authorities to a freshly generated account rather than restoring a backup.

## Independent review booking scope and recommendation

**Recommendation: Defer** owned Tezos `tz3` accounts under [DEC-027](../../docs/program/program-plan-v0.5.1.md#2-decision-log) and G3 until the remaining admission gates are closed:

1. **Library version**: Done here with `cggmp24 0.7.0`. Never create a real key with an alpha release.
2. **Physical reference iPhone and browser WASM runtime benchmarks**: Native `wasm32-unknown-unknown` compilation is verified, but Chromium WASM and iPhone latency/memory measurements for `Secp256r1` DKG, safe-prime setup, interactive signing, and presignatures remain unrun.
3. **Live Tezos testnet execution**: Verify `tz3` reveal and transfer acceptance against an Octez U025 node (including gas/storage behavior).
4. **Compromise/refresh policy decision**: `cggmp24 0.7.0` still has no key refresh. Either integrate a reviewed L2 refresh protocol or record an explicit owner decision accepting migration-only compromise recovery for `tz3`.
5. **L1 and L3 tests**: Service-side revocation of a stolen device and migration to a new account are not exercised here.
6. **Funded independent cryptographic review booking scope**:
   - `cggmp24 0.7.0` general-threshold (`t < n`) protocol and `Secp256r1` instantiation (beyond the Sept 2023 Kudelski `cggmp21` audit).
   - Presignature single-use state machine, crash-safety, and non-persistence guarantees if presignatures are used to meet browser latency targets.
   - `0x03` watermarked Blake2b-256 preimage binding (`DataToSign::from_different_digest`), canonical low-S enforcement, and `p2sk` reconstruction/exit zeroization.

See [verify.md](verify.md) for exact replay commands.
