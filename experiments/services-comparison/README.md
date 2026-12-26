# Services-language and Tezos-library comparison (P3-07)

Incremental empirical evidence for [P3-07](../../docs/program/tickets/p3-07.md) ([issue #30](https://github.com/dvkam/kukai/issues/30), decision targets `Q-08` and `Q-09`) under [DEC-015](../../docs/program/program-plan-v0.5.1.md#2-decision-log) and [DEC-023](../../docs/program/program-plan-v0.5.1.md#2-decision-log). `Q-08` and `Q-09` remain **Open** pending owner acceptance, the OCaml Cameleer/Why3 proof run, and the separate OIDC / WebAuthn / PostgreSQL library spikes.

## Frozen requirements and attacker assumptions

Both candidates target the exact same frozen pure authorization and recovery state machine derived from [initial-obligations-v0.1.json](../../docs/program/verification/initial-obligations-v0.1.json), [SigningApproval.tla](../signing-approval-model/SigningApproval.tla), and [Recovery.tla](../recovery-model/Recovery.tla), plus the shared test vectors in [vectors.json](vectors.json):

- **Authorization invariants (8)**: `OBL1_AuthorizedRelease`, `OBL4_NoReplayOrConfusion`, `OBL5_RevocationCutoff`, `OBL7_ApprovalBinding`, `OBL12A_NoPostRevokeApproval`, `OBL15A_DisplayedDigestBinding`, `OBL15B_IosConfirmation`, `OBL17_GenMonotonic`.
- **Recovery invariants (3)**: `REC6BTime`, `REC6COnce`, `REC6CFactor`.
- **Attacker assumptions**: `A-signer` (honest threshold signer enforcing release/recovery guards), `A-client` (honest display binding; compromised display residual is demonstrated separately in `SigningApproval.tla`), `A-factor` (unforgeable independent recovery factor), and `A-erase` (generation bump invalidates prior generation approvals).
- **Fixed Rust boundary**: Cryptography, threshold signer, and client core remain Rust on both platforms regardless of `Q-08` (DEC-015).

## Verification results

| Component | Toolchain / Pin | Scope & observed result | Status | Evidence |
| --- | --- | --- | --- | --- |
| Rust unbounded safety proof | Verus `0.2026.11.02.8bf68ee` (Rust `1.99.1`, Z3 `4.16.0`) | All 11 safety invariants proved inductively over all `u64` values and any number of transitions, for a model written in Verus (`26 verified, 0 errors`: 16 transitions and constructors, 4 reachability witnesses, 5 derived clones and `main`). All 8 injected safety-guard mutations rejected. | **Passed in CI** | [state_machine_proof.rs](rust/verus/state_machine_proof.rs) · [run.json](evidence/run.json) |
| Rust executable state machine, proof | Same Verus pin | `check.py` attaches [executable_contracts.rs](rust/verus/executable_contracts.rs) to the source text of `state_machine.rs` and proves that both constructors start in the exact initial state, and that every accepted transition keeps the 11 invariants and equals its TLA+ action (`26 verified, 0 errors`). All 11 faults injected into `state_machine.rs` rejected. Every transition is proved from a valid state; the fields are public, so a caller could build an invalid one. `check.py` refuses the known ways to make Cargo compile something else than the proof saw, such as macros, extra source files or new dependencies. It is a guard against mistakes and can't stop every deliberate change, so changes to this crate still need a review. The runtime check `safety_invariants_hold` is not proved. Refusals are checked only by the vectors. A weakened contract in `executable_contracts.rs` can still verify and changes only its checksum, so every change to that file needs a careful review. | **Passed in CI** | [state_machine.rs](rust/src/state_machine.rs) · [run.json](evidence/run.json) |
| Rust executable state machine, vectors | Rust `1.100.0` (`#![forbid(unsafe_code)]`) | All 15 signing vectors and 7 recovery vectors pass with zero warnings (`clippy -D warnings`, `rustfmt --check`). | **Passed in CI** | [state_machine.rs](rust/src/state_machine.rs) · [comparison.rs](rust/tests/comparison.rs) |
| Rust Tezos U025 unsigned op codec | Rust `1.100.0` (native `x86_64` + `wasm32-unknown-unknown`) | Byte-for-byte match against live Taquito `25.1.1` on 8 cases (`tz1 -> tz1`, `tz1 -> tz5`, `tz2 -> tz1`, `tz3 -> KT1`, `tz1`, `tz2` and `tz3` reveal, `tz4` reveal with 96-byte BLS proof). Pinned Octez U025 produced four of them: the two `tz1` transfers and the `tz1` and `tz4` reveals. Strict decoder rejects truncated bytes, trailing bytes, non-canonical Zarith, unknown tags, and explicit default `Unit` parameters (`NonCanonicalDefaultUnitParameters`). Library compiles cleanly to `wasm32-unknown-unknown`. | **Passed in CI** | [tezos_codec.rs](rust/src/tezos_codec.rs) · [check-rust-tezos-codec.cjs](../../tests/check-rust-tezos-codec.cjs) |
| OCaml + Gospel state machine | OCaml / Gospel / Cameleer / Why3 | Interface and implementation of 5 of the 12 signing functions and all 4 recovery functions, with Gospel specifications for all 11 invariants. The payload, chain, block, epoch, generation and revocation changes are missing, so this is not yet the frozen state machine. **Unrun**: not compiled. OCaml `5.5.2` conflicts with released Gospel `0.3.1` (`<= 5.3.0`) and Cameleer is absent from `opam-repository` `ee6d1bde`. An older compiler with the source-pinned Cameleer and Gospel revisions is an untried candidate ([toolchains.md](../../docs/program/capabilities/toolchains.md#ocaml-proof-tool-conflict)). | **Unrun** | [state_machine.mli](ocaml/state_machine.mli) · [state_machine.ml](ocaml/state_machine.ml) |
| Services library spikes (OIDC, WebAuthn, PostgreSQL) | Rust vs OCaml | Not yet executed in this PR. Required before finalizing the DEC-023 weighted score sheet. | **Open** | [rubric.md](rubric.md) |

## Selected Rust verifier notes (Verus vs Creusot)

Per P3-07, the selected Rust verifier is recorded even before `Q-08` closes: **Verus `0.2026.11.02.8bf68ee`** is the active Rust verifier candidate.

- **Empirical advantages observed**: Prebuilt checksum-pinned Linux x86_64 release archive (`36 MB`), verifies each file in about 3 seconds, and rejects every injected safety mutation with a postcondition error.
- **Tool limits observed**:
  - Requires its own pinned Rust `1.99.1` toolchain alongside the repository's Rust `1.100.0` toolchain.
  - Verus's bundled Z3 `4.16.0` binary links against `GLIBC_2.38` / `GLIBCXX_3.4.32` (works directly on Ubuntu 24.04 CI runners; on older Linux hosts such as Ubuntu 22.04, `check.py` falls back to the checksum-pinned official `z3_solver 4.16.0.0` `manylinux_2_27_x86_64` wheel via `VERUS_Z3_PATH`).
  - Overflow preconditions (`s.now < u64::MAX`, `s.now <= u64::MAX - s.approval_lifetime`) must be stated explicitly, which also surfaced checked-arithmetic requirements in the executable Rust crate.
  - Creusot `v0.14.0` remains untested (no prebuilt release binary; requires `nightly-2026-08-03` + `rustc-dev` + Why3/WhyMF build).

## Tezos encoding architecture across Rust client and signer (Q-09 input)

The pure Rust codec ([tezos_codec.rs](rust/src/tezos_codec.rs)) demonstrates how a single `#![forbid(unsafe_code)]` Rust crate can serve both platforms without duplicating Tezos serialization:

1. **Client core (Web WASM + iOS native)**: Compiles to `wasm32-unknown-unknown` (verified in CI) and native Rust (for iOS FFI) with only `blake2`, `sha2`, and `bs58`.
2. **Threshold signer**: Parses the exact raw unsigned bytes before signing (`decode_unsigned_op_strict`), rejecting non-canonical Zarith integers and explicit default `Unit` parameters so approval digests bind exact canonical bytes (closing the Octez-vs-Taquito normalization distinction recorded in [experiments/tezos-encoding/README.md](../tezos-encoding/README.md)).
3. **Differential oracles**: Continues to use pinned Octez `025-PsUshuai.operation.unsigned` and Taquito `25.1.1` as differential test oracles rather than shipping Taquito in the Rust signer. Extending the codec to full Micheline / FA2 / delegation / batch manager operations remains open for `Q-09` closure.

## Replay

From the repository root:

```sh
# 1. Rust formatting, lint, frozen vectors, and WASM library check (Rust 1.100.0)
cargo +1.100.0 fmt --manifest-path experiments/services-comparison/rust/Cargo.toml -- --check
cargo +1.100.0 clippy --manifest-path experiments/services-comparison/rust/Cargo.toml --locked --all-targets -- -D warnings
cargo +1.100.0 test --manifest-path experiments/services-comparison/rust/Cargo.toml --locked
cargo +1.100.0 check --manifest-path experiments/services-comparison/rust/Cargo.toml --locked --target wasm32-unknown-unknown --lib

# 2. Verus proofs of the model and of state_machine.rs + 19 automated mutation negative checks (Rust 1.99.1 + Verus 0.2026.11.02.8bf68ee)
python3 experiments/services-comparison/check.py

# 3. Live Rust vs Taquito 25.1.1 U025 differential check
cargo +1.100.0 build --locked --example tezos_codec_cli --manifest-path experiments/services-comparison/rust/Cargo.toml
node tests/check-rust-tezos-codec.cjs
```

## Remaining open items before closing P3-07

- Resolve a pinned, reproducible OCaml + Gospel + Cameleer + Why3 + SMT solver toolchain (or formally record OCaml's safety-gate failure if no supported combination exists), add the 7 missing signing transitions, and run the identical proofs and vectors on [ocaml/state_machine.mli](ocaml/state_machine.mli).
- Run the separate OIDC, WebAuthn, and PostgreSQL library integration spikes in Rust (and OCaml if it passes the safety gate).
- Populate final 0–5 scores in [rubric.md](rubric.md), apply the DEC-023 5% Rust tie-break, and obtain `dvkam` acceptance for `Q-08` and `Q-09` (plus P2-12 G2 review prerequisite).
