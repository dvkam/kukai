# Tezos tz4 dealerless DKG and reveal-proof evaluation

Empirical M6 evaluation for [Issue #16](https://github.com/dvkam/kukai/issues/16), [Issue #27](https://github.com/dvkam/kukai/issues/27), and [Issue #122](https://github.com/dvkam/kukai/issues/122): can an existing maintained library perform dealerless 2-of-3 BLS12-381 MinPk key generation (no single party ever holding the full `BLsk`), produce the Tezos U025 `tz4` reveal proof of possession, threshold-sign operations, and support resharing and unilateral exit without writing custom cryptography?

## Verdict

**Yes for native Rust (`commonware-cryptography 2026.12.0`); M8 still requires browser/iPhone packaging, live Tezos test-network execution, and independent specialist cryptographic review before admitting owned `tz4` accounts.**

`commonware-cryptography 2026.12.0` (`bls12381::dkg::feldman_desmedt`, rated `BETA` by Commonware) passes every native cryptographic requirement with zero custom cryptography:

- **Dealerless 2-of-3 DKG**: Joint-Feldman / Desmedt97 (`Mode::NonZeroCounter`, `Reveal::V1`) using an honest-majority fault model `N2f1` (`max_faults(n) = (n - 1) / 2`, giving exact quorum 2 for `n = 3`; `commonware-utils`'s built-in `N3f1` gives quorum 3 for `n = 3`). No single participant ever holds the complete `BLsk`.
- **Tezos U025 `tz4` reveal proof of possession**: `G2_PROOF_OF_POSSESSION` matches `BLS_POP_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_` byte-for-byte. All three 2-of-3 quorums (`{device, service}`, `{device, recovery}`, `{service, recovery}`) recover the exact same 96-byte `BLsig` over the 48-byte `BLpk`, verified independently with `blst 0.3.17` and accepted by the synthetic U025 reveal layout check (while proof-less reveals are rejected).
- **Threshold operation signing and unilateral exit**: `G2_MESSAGE` matches `BLS_SIG_BLS12381G2_XMD:SHA-256_SSWU_RO_POP_` byte-for-byte. `{device, recovery}` alone (service offline) recovers the exact same 96-byte `BLsig` over `[0x03 || unsigned_op]` as `{device, service}`, verified with `blst 0.3.17`.
- **Cheating-dealer detection**: A tampered private share that fails Feldman commitment verification is rejected by `Player::dealer_message` with `DealerMessageError::InvalidDealerShare`.
- **Resharing / share rotation**: Two surviving dealers (`{device, recovery}`) reshare to a fresh 2-of-3 committee preserving the exact 48-byte `BLpk` and `tz4` address while invalidating the replaced round-1 share.

`commonware-cryptography` also includes a non-interactive 1-round publicly verifiable DKG (`bls12381::dkg::golden`), which we verified in a standalone probe to pass 2-of-3 DKG, `blst` PoP/signing verification, and resharing, but upstream marks `golden` as `ALPHA`, so the committed test uses `feldman_desmedt` (`BETA`).

## Candidate survey

| Candidate | License | Curve / Orientation / DST | Empirical result | Audit / Maintenance / Platform status |
| --- | --- | --- | --- | --- |
| [`commonware-cryptography 2026.12.0`](https://docs.rs/commonware-cryptography/2026.12.0/commonware_cryptography/bls12381/dkg/index.html) (`feldman_desmedt` + `golden`) | MIT OR Apache-2.0 | BLS12-381 MinPk (`G1` 48B pk, `G2` 96B sig); exact Tezos `POP_DST` & `SIGN_DST` | **Passed** native 2-of-3 dealerless DKG, threshold PoP, reveal/transfer signing, unilateral exit, cheating-dealer rejection, and 2-dealer resharing (verified with `blst 0.3.17`) | Actively maintained; `bls12381` is `BETA` (`golden` is `ALPHA`); ongoing Asymmetric Research fuzzing and manual code review (e.g. #1071/#1813/#2945), **not** yet formally audited/`DELTA`. Uses `blst` (C/asm), so `wasm32-unknown-unknown` requires `clang` + a wasm C sysroot (failed locally without `clang`). |
| [`gennaro-dkg 1.0.0-rc6`](https://crates.io/crates/gennaro-dkg) + [`blsful 4.2.1`](https://crates.io/crates/blsful) | MIT OR Apache-2.0 | `blsful` `Bls12381G2Impl` is MinPk with exact Tezos `POP_DST` & `SIG_DST` and has a pure-Rust `bls12_381_plus` backend | **Failed to compile** (both native and `wasm32-unknown-unknown`): `gennaro-dkg 1.0.0-rc6` pulls `elliptic-curve-tools 0.1.2` -> `multiexp 0.4.2`, which fails with `E0277: G: Zeroize is not satisfied`; its optional `bls` feature also conflicts with `blst 0.3.17` (pins `blst 0.3.10`) | `gennaro-dkg` had a Kudelski Security audit, but the published crate is an unmaintained RC with broken transitive bounds. |
| [`KHADEVS/tz4-threshold`](https://github.com/KHADEVS/tz4-threshold) | MIT | BLS12-381 MinPk via Zcash `frost-core` Pedersen DKG over BLS12-381 G1 + Tezos `tz4` PoP & signing | Not adopted as a dependency (prototype only); demonstrates that `frost-core` over BLS12-381 G1 is a plausible pure-Rust WASM fallback if `blst`-in-WASM proves impractical | Single-author Nov 2026 prototype (0 stars, 0 forks, 3 commits, unaudited). |
| [`fastcrypto-tbls`](https://docs.rs/fastcrypto-tbls) | Apache-2.0 | Only exposes `ThresholdBls12381MinSig` (G2 pk, G1 sig — opposite Tezos MinPk) | Rejected without custom cryptography | Maintained by Mysten Labs, but wrong orientation for Tezos `tz4`. |
| [`drand/kyber`](https://github.com/drand/kyber) | MIT | Go BLS12-381 DKG / resharing | Rejected for Kukai's Rust/WASM wallet core | Audited (Sigma Prime, Kudelski) for Go/drand, not a Rust/WASM crate. |
| `threshold_crypto 0.4.0`, Celo BLS12-377, ZenGo `multi-party-bls` | MIT/Apache-2.0, Apache-2.0, GPL-3.0 | Wrong hash-to-curve DST, wrong curve (BLS12-377), or wrong orientation (MinSig) | Remain rejected — see [prior screen](../tz4-screen/README.md) | No viable Tezos MinPk dealerless path. |

## Remaining M8 gates before admitting owned tz4 accounts

Per [Issue #27](https://github.com/dvkam/kukai/issues/27), native DKG + reveal-proof verification does **not** by itself admit owned `tz4` accounts. Carrying `tz4` through M8 requires:

1. **Browser WASM build and measurement**: `commonware-cryptography`'s `bls12381` feature depends on `blst` (C/asm), which failed `cargo check --target wasm32-unknown-unknown` on this VM due to missing `clang`. M8 must either ship a reproducible `clang`/wasm32 build of `blst` (and measure browser + iPhone latency/bundle size) or adopt a pure-Rust BLS12-381 backend.
2. **Transport and log-agreement layer**: `feldman_desmedt` requires authenticated/encrypted dealer-to-player channels, strict round-number monotonicity (never reuse a round counter), and participant agreement on the finalized `DealerLog` set before calling `Player::finalize`.
3. **Live Tezos test-network execution**: Run a real `tz4` reveal (with dealerless threshold PoP) and transfer on a live Tezos U025+ test network or Octez sandbox, plus physical iPhone and browser tests.
4. **Independent specialist cryptographic review**: `commonware-cryptography`'s `bls12381` module is `BETA` (with Asymmetric Research fuzzing and manual review, not yet a formal published audit / `DELTA`), and our 2-of-3 instantiation uses `N2f1` rather than Commonware's default `N3f1`.

## Reproducible check

Run from the repository root with Rust `1.100.0`:

```sh
cargo +1.100.0 fmt --manifest-path experiments/tz4-dkg/Cargo.toml -- --check
cargo +1.100.0 clippy --manifest-path experiments/tz4-dkg/Cargo.toml --locked --all-targets -- -D warnings
cargo +1.100.0 test --manifest-path experiments/tz4-dkg/Cargo.toml --locked
```
