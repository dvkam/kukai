# C3 Measured Usability and Latency Review (`P3-08`, Issue #31)

- **Baseline**: [Program Plan v0.5.1](../program-plan-v0.5.1.md) (`SHA-256: 8d3c20806b3dc566811d6f464c6c6bcd76fc8d38bb4aea8fd0a3d0b471c1ddf6`)
- **Ticket**: [P3-08](../tickets/p3-08.md) — **Accountable owner**: `dvkam` — **Owner acceptance**: `Not claimed`
- **Machine-readable ledger**: [`ledger.json`](ledger.json) — verified against 22 selected JSON files (out of 37 evidence/observation JSON files under `experiments/`) by [`scripts/check-c3-review.py`](../../../scripts/check-c3-review.py)
- **Overall C3 verdict**: `BLOCKED_FAIL_SECP256K1_ONBOARDING` — **BLOCKED / FAIL on secp256k1 WASM onboarding latency.** Physical iPhone, WebKit, distributed transport, and human-usability gates remain **UNRUN** (no production gate has passed; see [poc-scope.md](../poc-scope.md) and [v1-done.md](../v1-done.md)).

---

## 1. Minimum & Optional Curves — Verified Browser WASM and Native Measurements

All numbers below are verified directly against 22 selected JSON artifacts (nearest-rank percentiles recomputed from raw samples where present). **None** of these runs include physical iPhone hardware, WebKit/Safari, live OAuth/passkey provider delay, or multi-party network transport. All Ethereum/Base secp256k1 numbers below were measured on `cggmp24 0.7.0` (upgraded from `0.7.0-alpha.3` in [PR #117](https://github.com/dvkam/kukai/pull/117) to fix GHSA-8rvc-c42h-gjmq and GHSA-4rfx-jcfc-7v4p). With 10 samples in the secp256k1 browser run, nearest-rank `p95` and `p99` are simply the slowest run (`max`).

### 1.1 Browser WASM measurements (Linux x86_64 headless Chromium, all participants in one process)

| Curve & operation | Samples | Cold / Setup | min | p50 | p90 | p95 | p99 | max | Source |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Ed25519 FROST WASM init | 1 | `151.3 ms` | — | — | — | — | — | — | [ed25519 latency JSON](../../../experiments/ed25519-signing/browser/evidence/latency-2026-11-25.json) |
| Ed25519 Solana DKG (2-of-3) | 200 | `59.0 ms` cold | `6.0 ms` | `6.8 ms` | `11.3 ms` | `15.3 ms` | `24.5 ms` | `28.9 ms` | [ed25519 latency JSON](../../../experiments/ed25519-signing/browser/evidence/latency-2026-11-25.json) |
| Ed25519 Solana sign (2-of-3) | 200 | `6.5 ms` cold | `1.3 ms` | `1.6 ms` | `2.7 ms` | `3.1 ms` | `6.7 ms` | `10.2 ms` | [ed25519 latency JSON](../../../experiments/ed25519-signing/browser/evidence/latency-2026-11-25.json) |
| Ed25519 Tezos `tz1` DKG (2-of-3) | 200 | `14.2 ms` cold | `5.9 ms` | `6.8 ms` | `11.2 ms` | `15.9 ms` | `32.3 ms` | `77.6 ms` | [ed25519 latency JSON](../../../experiments/ed25519-signing/browser/evidence/latency-2026-11-25.json) |
| Ed25519 Tezos `tz1` sign (2-of-3) | 200 | `6.9 ms` cold | `1.3 ms` | `1.6 ms` | `2.4 ms` | `2.9 ms` | `6.4 ms` | `7.2 ms` | [ed25519 latency JSON](../../../experiments/ed25519-signing/browser/evidence/latency-2026-11-25.json) |
| secp256k1 `cggmp24 0.7.0` WASM init | 1 | `88.7 ms` | — | — | — | — | — | — | [secp256k1 latency JSON](../../../experiments/secp256k1-signing/browser/evidence/latency-2026-12-25.json) |
| secp256k1 one-time setup (`cggmp24 0.7.0`: `core_dkg` + `safe_primes` + `auxiliary`) | 1 | `582,198.0 ms` (`19.7 ms` + `335,123.4 ms` + `247,054.9 ms`) | — | — | — | — | — | — | [secp256k1 latency JSON](../../../experiments/secp256k1-signing/browser/evidence/latency-2026-12-25.json) |
| secp256k1 user-quorum reconstruction | 1 | `0.3 ms` | — | — | — | — | — | — | [secp256k1 latency JSON](../../../experiments/secp256k1-signing/browser/evidence/latency-2026-12-25.json) |
| secp256k1 Ethereum interactive sign (`cggmp24 0.7.0`) | 10 | `17,345.1 ms` cold | `17,148.0 ms` | `17,588.5 ms` | `19,193.6 ms` | `20,435.6 ms` | `20,435.6 ms` | `20,435.6 ms` | [secp256k1 latency JSON](../../../experiments/secp256k1-signing/browser/evidence/latency-2026-12-25.json) |
| secp256k1 Base interactive sign (`cggmp24 0.7.0`) | 10 | `17,388.5 ms` cold | `17,039.5 ms` | `17,355.6 ms` | `17,855.6 ms` | `19,432.2 ms` | `19,432.2 ms` | `19,432.2 ms` | [secp256k1 latency JSON](../../../experiments/secp256k1-signing/browser/evidence/latency-2026-12-25.json) |
| secp256k1 presignature generation (`cggmp24 0.7.0`) | 10 | `17,250.3 ms` cold | `16,760.8 ms` | `17,719.9 ms` | `18,427.2 ms` | `21,504.0 ms` | `21,504.0 ms` | `21,504.0 ms` | [secp256k1 latency JSON](../../../experiments/secp256k1-signing/browser/evidence/latency-2026-12-25.json) |
| secp256k1 presignature issue & combine (`cggmp24 0.7.0`) | 10 | `1.2 ms` cold | `1.1 ms` | `1.2 ms` | `1.3 ms` | `2.0 ms` | `2.0 ms` | `2.0 ms` | [secp256k1 latency JSON](../../../experiments/secp256k1-signing/browser/evidence/latency-2026-12-25.json) |

### 1.2 Native Linux measurements & optional Tezos curves (`tz2`, `tz3`, `tz4`)

| Curve & measurement | Observed values | Notes & scope | Source |
|---|---|---|---|
| Ed25519 native DKG (`n=10`) | median `5.77 ms`, max `20.56 ms`; `KeyPackage` `134 B` | Shared Linux x86_64 release binary, in-process | [minimum-keys native JSON](../../../experiments/minimum-keys-admission/evidence/native-results.json) |
| secp256k1 native setup & sizes (`cggmp24 0.7.0`) | core DKG `7 ms`, safe primes `133,704 ms`, aux `68,729 ms` (total `202,440 ms`, `3.4x` onboarding target); `AuxInfo` `13,357 B`, full share `14,022 B` | Single-run native release timings; still exceeds 60 s target | [minimum-keys native JSON](../../../experiments/minimum-keys-admission/evidence/native-results.json) |
| secp256k1 native sign & HD derive (`cggmp24 0.7.0`) | Ethereum `4,326 ms`, Base `5,087 ms`; HD derive (2 paths) `0.36 ms`; HD presignature `3,975 ms` | Single observations on Linux; native presig store tests exit `0` | [minimum-keys native JSON](../../../experiments/minimum-keys-admission/evidence/native-results.json), [presig run JSON](../../../experiments/secp256k1_presignatures/evidence/run.json) |
| Tezos `tz2` (secp256k1) | Offline private-namespace reveal+transfer `taquito_verified: true`; shares secp256k1 CGGMP24 cost | Native-only; exposed high-S verifier bug in `tezos_crypto_rs 0.6.0`; WASM & iOS **UNRUN** | [tz2 namespace JSON](../../../experiments/secp256k1-signing/exit/evidence/tz2-local-namespace.json), [tz2 admission](../../../experiments/secp256k1-signing/tz2-admission.md) |
| Tezos `tz3` (P-256) | Native Linux admission & offline private-namespace exit verified in CI (`cggmp24 0.7.0`, upgraded in [PR #117](https://github.com/dvkam/kukai/pull/117), recommended **DEFERRED**); no committed latency JSON | Native-only (`experiments/p256-signing/`); browser WASM & iOS **UNRUN** | [p256-signing README](../../../experiments/p256-signing/README.md), [P3-03 ticket](../tickets/p3-03.md) |
| Tezos `tz4` (BLS12-381) | Native 2-of-3 signing (trusted-dealer shares) & offline private-namespace exit verified in CI, plus compatibility screen (3 checks exit `0`); no committed latency JSON | In scope by owner decision of 26 December 2026 ([#16](https://github.com/dvkam/kukai/issues/16)), not admitted ([PR #118](https://github.com/dvkam/kukai/pull/118), `Q-28` open); dealerless key setup, browser WASM & iOS **UNRUN** | [tz4 admission](../../../experiments/tz4-screen/tz4-admission.md), [tz4 screen JSON](../../../experiments/tz4-screen/evidence/run.json) |

---

## 2. Task Comparison & Delay Separation (Provider vs Cryptographic vs Application)

| Journey | Cryptographic delay (measured) | Application / UI delay (measured, Chromium local) | Provider & network delay | Status / gaps |
|---|---|---|---|---|
| **Onboarding** | Ed25519 WASM DKG p90 `11.2–11.3 ms`; **secp256k1 WASM setup (`cggmp24 0.7.0`) `582,198.0 ms` (`9.7x` target)** | Inherited Angular mobile nav (`n=120`): baseline import `120/120 failed`; candidate import p50 `241.1 ms` / p90 `313.3 ms`, cold home p90 `4,106.7 ms`. Home 3D viewer eager `935,194 B` -> on-demand p50 `8,774.3 ms`. | **UNRUN** (external HTTP blocked in all benchmarks) | Fails 60 s target on secp256k1 WASM; full v1 React/iOS onboarding **UNRUN**. Sources: [mobile-nav](../../../experiments/web-wallet-performance/evidence/mobile-navigation-2026-11-25.json), [viewer](../../../experiments/web-wallet-performance/evidence/viewer-2026-11-25.json). |
| **Returning login** | Local share unwrap functional in [device-custody-browser](../../../experiments/device-custody-browser/evidence/browser-results.json) & [browser-prf](../../../experiments/browser-prf/evidence/run.json); **wall-clock distributions UNRUN** | Watch-only account picker (`n=100` each): pointer open p90 `317.3 ms`, keyboard return p90 `345.1 ms` (animation-bound). Portfolio refresh (2,000 tokens returning): p50 `231.6 ms` -> `108.5 ms` (p90 `242.0 ms`). | **UNRUN** (live Google/Apple OAuth, passkey sync, and RPC unmeasured) | Reference iPhone & WebKit returning auth (< 3 s p90) **UNRUN**. Sources: [account-picker](../../../experiments/web-wallet-performance/evidence/account-picker-2026-11-25.json), [balance-refresh](../../../experiments/tezos-balance-refresh/observations/chromium-156-shared-host.json). |
| **Signing** | Ed25519 WASM p90 `2.4–2.7 ms`; secp256k1 interactive WASM p90 `17,855.6–19,193.6 ms`; secp256k1 presig issue p90 `1.3 ms` (gen p90 `18,427.2 ms`) | Signing confirmation UI on v1 React/iOS **UNRUN**; approval state machine verified by TLC (`exit_code: 0`) | **UNRUN** (multi-party authenticated transport & RPC broadcast unmeasured) | ~17–19 s interactive secp256k1 WASM is an empirical usability finding; Section 4 has no signing target (`LB-06`). Sources: [signing-approval-model](../../../experiments/signing-approval-model/evidence/run.json). |
| **Recovery** | Browser custody functional pass (`20-event trace`, `0/81 secret leaks`, FROST refresh/repair/restore gen 1->5, dispute deadline `4`); TLC recovery model `exit_code: 0` | End-to-end browser recovery UI timing & C2 human participant recovery **UNRUN** | **UNRUN** | Functional state machine verified; human unaided completion & wall-clock timing **UNRUN**. Sources: [browser-results](../../../experiments/device-custody-browser/evidence/browser-results.json), [recovery-model](../../../experiments/recovery-model/evidence/run.json). |
| **Unilateral exit** | Ed25519 private-namespace proof (`distinct_namespace: true`, `tz1` `taquito_verified: true`, SOL & SPL revoke local smoke). secp256k1 private-namespace threshold exit: setup `204,690 ms`, challenge `3,429 ms`, Ethereum `3,246 ms`, Base `3,125 ms`; `tz2` `taquito_verified: true`. | Offline CLI/tooling only; human-guided exit UX **UNRUN** | `0 ms` (offline by design, services blocked) | Local Linux namespaces verified; clean-machine portability, funded testnet broadcast, and full asset coverage remain open ([P3-06](../tickets/p3-06.md)). Sources: [ed25519 exit](../../../experiments/ed25519-signing/exit/evidence/result.json), [secp256k1 threshold exit](../../../experiments/secp256k1-signing/exit/evidence/threshold-namespace-run.json), [secp256k1 reconstruct](../../../experiments/secp256k1-signing/exit/evidence/run.json). |

---

## 3. Custody Design Impact on Web-Only Users, Confirmation Frequency, and Comprehension

1. **Web-only users**: Under [`experiments/web_limits/`](../../../experiments/web_limits/README.md) (`exit_code: 0`), zero-value permission grants (ERC-20 approvals, permits, operator grants, Tezos delegations, EIP-7702) and transfers above the rolling web budget return `ios_required`. **Web-only users without an enrolled iOS device cannot complete those operations on web.** Furthermore, WebAuthn CTAP 2.1 PRF ([`experiments/browser-prf/`](../../../experiments/browser-prf/README.md)) sits outside the Baseline 2025 browser floor (`Q-07` open), and unsupported authenticators must be refused.
2. **Confirmation frequency & R-22 residual**: As [Program Plan v0.5.1](../program-plan-v0.5.1.md) Section 6 specifies and [`experiments/device-custody-browser/evidence/browser-results.json`](../../../experiments/device-custody-browser/evidence/browser-results.json) demonstrates (`combined_web_and_service_residual_r22_demonstrated: true`), a malicious web origin colluding with a compromised service **defeats iPhone confirmation too**, because the web share and the service share are already enough for a 2-of-3 quorum. iPhone confirmation protects against a malicious website **alone** (when the service is honest and enforces confirmation) while increasing confirmation frequency for high-risk or above-budget operations (`Q-30`, `Q-31` open). Only a custody design in which every signature requires a share on the iPhone (one of the `Q-01` options) stops the combined web + service threat.
3. **Comprehension**: [Inherited web UX review](../ux/inherited-web-review.md) verified keyboard/focus/a11y fixes in headless Chromium, but **zero human usability sessions** have been run for transaction comprehension, recovery flows (C2), or unilateral-exit exceptions (non-exportable Ed25519 keys, old-address residual exposure under DEC-025).

---

## 4. Pass / Fail Verdicts Against Original Program Targets (No Threshold Revisions)

Per [P3-08](../tickets/p3-08.md), no failed target has been revised or relabeled as passing (`threshold_revised: false` across all rows in [`ledger.json`](ledger.json)). Under [POC-002](../poc-scope.md#time-limits) (accepted 27 December 2026), no time limit is accepted yet and the 60-second onboarding target below is itself a proposal; the original `FAIL` verdict against that proposal is retained here without revising the baseline. Section 4 of [Program Plan v0.5.1](../program-plan-v0.5.1.md) defines no signing latency target (`R-15` references only the onboarding and returning-login targets), so the three signing rows carry `NO_TARGET` and the missing signing target is returned to `dvkam` in `LB-06` (~17–19 s interactive secp256k1 WASM signing is recorded as an empirical usability finding, not a failed Section 4 target).

| Section 4 quality target | Original target | Verdict | Empirical basis |
|---|---|---|---|
| New wallet onboarding (Ed25519 WASM component) | p90 < 60 s, excluding provider delays | PASS_COMPONENT_ONLY | Solana DKG p90 `11.3 ms`, Tezos `tz1` DKG p90 `11.2 ms` (`n=200`). |
| New wallet onboarding (secp256k1 WASM component) | p90 < 60 s, excluding provider delays | FAIL | Single observed `cggmp24 0.7.0` WASM setup `582,198.0 ms` (`9.7x` target); native `202,440 ms` (`3.4x` target). |
| New wallet onboarding (complete journey) | p90 < 60 s, excluding provider delays | UNRUN | No full v1 React/iOS/WebKit onboarding measurement. |
| Returning authentication | p90 < 3 s on reference devices | UNRUN | Reference iPhone & WebKit unrun; Chromium watch-only picker p90 `317.3–345.1 ms` is UI switching only. |
| Signing latency (Ed25519 WASM component) | No Section 4 signing target (missing; to be set at G1) | NO_TARGET | Solana p90 `2.7 ms`, Tezos `tz1` p90 `2.4 ms` (`n=200`). |
| Signing latency (secp256k1 interactive WASM) | No Section 4 signing target (missing; to be set at G1) | NO_TARGET | Empirical usability finding (`cggmp24 0.7.0`): Ethereum p90 `19,193.6 ms`, Base p90 `17,855.6 ms` (`n=10`) — too slow synchronously. |
| Signing latency (secp256k1 presig issue+combine) | No Section 4 signing target (missing; to be set at G1) | NO_TARGET | Issue+combine p90 `1.3 ms` (`n=10`), but presig generation costs p90 `18,427.2 ms` + single-use durability (`Q-19`). |
| Primary interactions | 60 fps web, 120 fps ProMotion iPhone | UNRUN | No frame-rate recordings on v1 web or physical iPhone. |
| Transaction comprehension | Pass rate per task fixed at G1 | UNRUN | G1 protocol open (`P1-03`/`P1-04`); zero participant tests. |
| Accessibility | WCAG 2.2 AA on web, VoiceOver and Dynamic Type on iOS | UNRUN | Only inherited Angular keyboard/focus fixes retested in Chromium. |
| Recovery (unaided) | Unaided participant completion share fixed at G1 (validated at C2) | UNRUN | Browser state machine & TLC passed; zero participant tests. |
| Web performance (Appendix W) | Chunk/WASM byte gates + Chromium 4x CPU throttle p95 over 10 runs fixed at G1 | UNRUN | Thresholds not fixed at G1; no dedicated 4x throttled `apps/web` run. |

---

## 5. Open Gates & Excluded Evidence Inventory

### 5.1 Open gates (explicitly separated from verified measurements)

- **Physical iPhone (`UNRUN`, deferred under POC-001)**: SwiftUI/iOS Ed25519 & secp256k1 latency, Secure Enclave/Keychain custody, VoiceOver/Dynamic Type, and 120 fps ProMotion interactions.
- **WebKit / Safari (`UNRUN`)**: WASM latency, WebAuthn PRF, IndexedDB persistence, and UI controls.
- **G1 measurement protocol (`OPEN`)**: [P1-03](../tickets/p1-03.md) (#10) and [P1-04](../tickets/p1-04.md) (#11) have not yet frozen reference devices, network profiles, task scripts, sample sizes, or pass thresholds (including a signing latency target).
- **Human usability & C2 recovery (`UNRUN`)**: Zero participant trials for onboarding, comprehension, recovery, or unilateral exit.
- **Distributed transport & provider latency (`UNRUN`)**: Live OAuth/passkey delay, authenticated multi-party signing transport, database reservation latency, and public RPC broadcast.
- **Browser custody wall-clock distributions (`UNRUN`)**: `browser-results.json` verifies functional invariants and leakage audits, not unwrap/recovery latency percentiles.
- **Optional Tezos curves**: `tz2` WASM/iOS **UNRUN**; `tz3` native admission & offline exit merged ([PR #111](https://github.com/dvkam/kukai/pull/111), upgraded to `cggmp24 0.7.0` in [PR #117](https://github.com/dvkam/kukai/pull/117), recommended **DEFERRED**), browser WASM/iOS **UNRUN**; `tz4` native 2-of-3 trusted-dealer signing & offline exit merged ([PR #118](https://github.com/dvkam/kukai/pull/118); in scope by owner decision of 26 December 2026 on [#16](https://github.com/dvkam/kukai/issues/16), not admitted), dealerless key setup & browser WASM/iOS **UNRUN**.

### 5.2 Excluded evidence files (15 of 37 JSON files under `experiments/`)

The following 15 evidence/observation JSON files exist on this branch and are intentionally outside the 22 selected latency/usability ledger sources (superseded `0.7.0-alpha.3` run, post-C3 M1 single-device desktop run, build/harness metadata, non-latency unit-test logs, or duplicate raw sample dumps):

- `experiments/ed25519-signing/browser/evidence/run.json`
- `experiments/ed25519-signing/browser/evidence/samples.json`
- `experiments/ed25519-signing/evidence/lifecycle/run.json`
- `experiments/ed25519-signing/evidence/native-results.json`
- `experiments/ed25519-signing/exit/evidence/run.json`
- `experiments/secp256k1-signing/browser/evidence/latency-2026-12-24.json`
- `experiments/secp256k1-signing/browser/evidence/run.json`
- `experiments/secp256k1-signing/exit/evidence/local-smoke.json`
- `experiments/secp256k1-signing/exit/evidence/namespace-2026-12-25.json`
- `experiments/secp256k1-signing/browser/device/evidence/pc-2026-12-27.json` (post-C3 milestone M1 single-device desktop Chromium measurement from PR #134: key ready p90 `155.4 s` at 50 ms delay, signature ready p90 `8.9 s`; tracked under #122 M1, does not alter C3 verdict)
- `experiments/services-comparison/evidence/run.json`
- `experiments/solana-fees/evidence/recipient-account-run.json`
- `experiments/solana-fees/evidence/run.json`
- `experiments/tezos-balance-refresh/observations/chromium-156-diagnostics.json`
- `experiments/token_amounts/evidence/run.json`

---

## 6. Decision Loopbacks Returned to Owner (`dvkam`)

| ID | Targets | Empirical finding requiring owner decision |
|---|---|---|
| **LB-01** | `Q-01`, `Q-19`, `R-15`, `P2-04 (#15)`, `P3-09 (#32)` | secp256k1 setup on `cggmp24 0.7.0` (upgraded from `0.7.0-alpha.3` in PR #117 to fix two critical advisories) took `582,198.0 ms` WASM (`9.7x` the 60 s target) and `202,440 ms` native (`3.4x` target); interactive WASM signing took `17,855.6–19,193.6 ms` p90. |
| **LB-02** | `Q-19`, `P2-04 (#15)`, `P3-05 (#28)` | Usable secp256k1 WASM signing depends on precomputed presignatures (`1.2 ms` p50 / `1.3 ms` p90 issue), which shifts `18,427.2 ms` p90 into background generation and mandates strict single-use persistence and revocation destruction. |
| **LB-03** | `Q-01`, `Q-26`, `Q-30`, `R-22`, `P2-06 (#17)` | `web_limits` blocks web-only users from zero-value permissions and above-budget transfers (`ios_required`), while browser custody confirmed the combined malicious-web + compromised-service residual (`R-22`) that defeats iPhone confirmation unless every signature requires an iPhone share. |
| **LB-04** | `Q-07`, `Q-29`, `P2-02 (#13)`, `P3-05 (#28)` | WebAuthn PRF falls outside Baseline 2025 browsers and must refuse unsupported authenticators; Chromium IndexedDB stores non-extractable WebCrypto keys alongside ciphertext on disk. |
| **LB-05** | `Q-27`, `Q-28`, `P3-02 (#25)`, `P3-03 (#26)`, `P3-04 (#27)`, `P3-09 (#32)` | `tz2` inherits secp256k1 latency and exposed a high-S verifier bug in `tezos_crypto_rs 0.6.0`; `tz3` native admission & offline exit merged in PR #111 and upgraded to `cggmp24 0.7.0` in PR #117 (recommended deferred, WASM/iOS unrun); `tz4` native trusted-dealer 2-of-3 signing & offline exit merged in PR #118 (in scope by owner decision of 26 December 2026 on #16, not admitted; dealerless key setup, browser WASM & iOS **UNRUN**). |
| **LB-06** | `P1-03 (#10)`, `P1-04 (#11)`, `R-15` | Section 4 of Program Plan v0.5.1 defines no signing latency target (`R-15` only cites onboarding and login targets); a formal signing latency target should be fixed at G1. |
