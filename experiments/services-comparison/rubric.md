# DEC-023 Services-Language Scoring Rubric (P3-07)

Published before any OCaml measurement and before final scoring, but in the same commit (`a672603b`) as the first Rust proof and codec results, under [P3-07](../../docs/program/tickets/p3-07.md) (decision targets `Q-08`, `Q-09`) and [DEC-023](../../docs/program/program-plan-v0.5.1.md#2-decision-log).

## 1. Mandatory safety gate (pass / fail)

Before weighted scoring applies, each candidate must prove every specified safety property of the frozen pure authorization and recovery state machine (`OBL1`, `OBL4`, `OBL5`, `OBL7`, `OBL12A`, `OBL15A`, `OBL15B`, `OBL17`, `REC6BTime`, `REC6COnce`, `REC6CFactor`) over unbounded integer/clock domains and demonstrate that mutating each safety guard causes proof failure.

- **Rust candidate verifier**: Verus (`0.2026.11.02.8bf68ee`) or Creusot (`v0.14.0`). Selected Rust verifier recorded even if OCaml wins services.
- **OCaml candidate verifier**: Gospel + Cameleer + Why3 + SMT solver(s).
- A failed or unproved required safety property disqualifies that candidate from selection; if neither candidate has a passing proof, choose neither and reopen the requirement or toolchain assumption through review.

## 2. Weighted scoring dimensions (0 to 5 scale)

Weighted total = `0.30 * proof_effort + 0.25 * library_support + 0.15 * defects_found + 0.15 * tooling_friction + 0.15 * cross_language_sync` (max 5.00).

| Dimension | Weight | Score 0 | Score 3 | Score 5 |
| --- | ---: | --- | --- | --- |
| Proof effort | 30% | Invariants cannot be stated or discharged without unsound axioms. | All 11 invariants proved with moderate manual lemma annotations and solver hints. | All 11 invariants + reachability witnesses proved inductively with minimal annotations and fast deterministic solver runs (< 5 s per file). |
| Library support | 25% | Missing or broken crates/packages for any of OIDC, WebAuthn, PostgreSQL, or Tezos encoding. | All 4 spikes work with thin wrappers or pinned forks, with manageable maintenance cost. | All 4 spikes (OIDC, WebAuthn, PostgreSQL, Tezos encoding) use battle-tested, pinned libraries with strict canonical verification and clean async/CI ergonomics. |
| Defects found | 15% | Verifier misses injected guard mutations or masks boundary/overflow bugs. | Verifier catches all injected guard mutations and basic boundary errors. | Verifier catches all injected guard mutations plus real subtle bugs (overflow, non-canonical encoding, stale digest reuse) during development. |
| Tooling friction | 15% | Toolchain cannot be installed reproducibly on Linux CI or conflicts with compiler pins. | Reproducible CI setup requires custom build steps or separate compiler pin, but runs reliably. | Single checksum-pinned binary or package install, reproducible on Linux CI with fast feedback and clear diagnostics. |
| Cross-language synchronization | 15% | Requires duplicate state machines, codecs, and wire schemas across languages with manual drift checks. | Shared schema/codegen bridges two languages with automated conformance tests. | Single language (`Rust-only` scores 5 per DEC-023): pure state machine, signer, client core (native + WASM), and Tezos codec share one codebase. |

## 3. DEC-023 tie-break rule

If both candidates pass the mandatory safety gate and their weighted totals are within **5%** of each other (`|score_ocaml - score_rust| / max(score_ocaml, score_rust) <= 0.05`), **Rust wins** because a single-language architecture is simpler.

## 4. Current measurement status

| Candidate | Safety gate | Proof effort (30%) | Library support (25%) | Defects found (15%) | Tooling friction (15%) | Cross-language sync (15%) | Weighted total |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Rust (Verus `0.2026.11.02.8bf68ee`) | **Passed locally** on the model and on `state_machine.rs` (26 verified, 0 errors each; 19/19 mutations rejected) | Measured (raw notes in [README.md](README.md)) | Partial: Tezos U025 codec verified; OIDC, WebAuthn, PostgreSQL spikes **Open** | Measured on state machine + Tezos codec | Measured (pinned release zip + Rust 1.99.1; glibc 2.38/2.39 Z3 note) | 5 (per DEC-023) | **Pending remaining library spikes** |
| OCaml (Gospel + Cameleer + Why3) | **Unrun** (7 of 12 signing functions missing; no toolchain combination tried) | **Open** | **Open** (OIDC, WebAuthn, PostgreSQL, Octez lib integration) | **Open** | P0-03 pin conflicts (`ocaml 5.5.2` vs `gospel 0.3.1 <= 5.3.0`; Cameleer absent from opam-repository `ee6d1bde`) | **Open** | **Pending OCaml proof & spikes** |
