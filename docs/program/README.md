# Wallet program

These records define the program and its execution status.

- [Program plan v0.5.1](program-plan-v0.5.1.md) preserves the uploaded planning baseline byte for byte. It names cggmp24 0.7.0-alpha.3, which has [two critical faults](capabilities/README.md#security-and-audit-boundaries). The experiments use 0.7.0.
- [Release 1 definition of done](v1-done.md) lists the production evidence and launch verdict.
- [Inherited web wallet UX handover](ux/inherited-web-review.md) records the browser walkthrough and retests.
- [C3 measured usability and latency review](c3-review/README.md) compiles the empirical C3 evidence ledger, target verdicts, open gates, and owner loopbacks for P3-08.
- [Solo PoC scope](poc-scope.md) records the current unfunded execution decision.
- [Merge policy](merge-policy.md) requires green GitHub CI and an interrogate round for every future PR.
- [Charter](charter.md) records accepted scope, exclusions, research gaps, and decision authority.
- [Owner register](owners.md) assigns the 33 open questions and 27 risks to `dvkam`.
- [Dependency watch](dependency-watch.md) covers weekly and PR advisory checks and the inherited wallet triage for R-13.
- [Decision record](decisions.md) separates accepted decisions from proposals.
- [React web app layout](react-web-layout.md) records the `apps/web` folder layout, toolchain pins, and provisional first read-only journey for M4a.
- [Provenance inventory](provenance/README.md) pins inherited sources and records the PoC reuse boundary.
- [Capability survey](capabilities/README.md) records cryptographic APIs, audit limits, build evidence, and toolchain conflicts.
- [Custody threat model and shared experiment cases](threat-model/README.md) map candidate paths, attackers and expected results.
- [Initial verification obligations](verification/README.md) preserve the source properties and propose review and evidence rules.
- [Ed25519 signing experiment](../../experiments/ed25519-signing/README.md) checks native user-quorum signing through Solana and Tezos verifier libraries.
- [Browser device-share custody experiment](../../experiments/device-custody-browser/README.md) exercises non-extractable WebCrypto/IndexedDB share storage, revocation/rotation, cutoff races, recovery re-enrollment, and adversarial controls in Chromium WASM.
- [secp256k1 signing experiment](../../experiments/secp256k1-signing/README.md) checks native user-quorum signing and reconstruction with Ethereum and Base transaction formats.
- [G3 key admission and architecture review packet](g3-review/README.md) compiles the empirical Phase 3 evidence, per-key admission vs deferral recommendations, and open blockers for issue #32 (`Q-27`).
- [Phase 0 to 3 tickets](tickets/README.md) record the decision and feasibility backlog.
- [GitHub issue index](tickets/github-issues.md) links the 32 published tickets.

The owner authorized issue execution on 20 November 2026, then limited current work to a solo, unfunded PoC. The capability records and experiments contain the evidence collected so far. No production gate has passed. GitHub issues and linked pull requests track execution. The local ticket files retain the original publication bodies as historical specifications.

[Verification commands](verify-records.md) reproduce the register and publication counts.
