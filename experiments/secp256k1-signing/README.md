# secp256k1 signing experiment

This is test-only native and browser work for [issue #15](https://github.com/dvkam/kukai/issues/15), under [POC-001](../../docs/program/poc-scope.md). The accountable owner is `dvkam`. The agent implements and checks the experiment. Independent specialist review and owner acceptance are not claimed.

## Question and prerequisites

Can the pinned CGGMP24 implementation generate a two-of-three key, sign Ethereum and Base transaction bytes with only the user's device and recovery shares, and reconstruct the same private key without the service share?

The tested boundaries come from issue #15: dealerless key generation, threshold signing, user-quorum reconstruction, transaction verification, and restored key-share material. Participant 0 represents the device, participant 1 the service, and participant 2 the recovery share. This is an A1 candidate experiment, not a custody decision. The audience decision in #8 and the full threat model in #12 remain open.

All parties run in one Linux process through the library's in-memory simulator. It stands in for confidential, authenticated channels and agreed participant identities. No network or authentication security is established. Randomness comes from the operating system. Each protocol execution needs a fresh random execution ID. Keys are temporary and hold no assets. No transaction is broadcast.

The user is assumed to hold the recovery share separately from the device. Removing the service material tests signing inputs, not memory erasure or a firewall-blocked exit tool. Reconstruction deliberately places the complete test private key in one process. It does not demonstrate safe export, backup encryption, or a secure recovery interface.

## Inputs and expected outcomes

The manifest pins CGGMP24 0.7.0 and Alloy transaction libraries. Cargo.lock pins transitive dependencies and registry checksums. Rust 1.100.0 is the compiler. CGGMP24 uses its default security level with the num-bigint backend. The `spof` feature enables reconstruction for the exit experiment. The unsafe raw-hash feature and HD derivation are disabled. Signing must hash the complete transaction preimage with Keccak-256 through `DataToSign`.

Until 25 December 2026 this experiment used 0.7.0-alpha.3. Two critical advisories affect every release up to 0.7.0-alpha.4 and are fixed in 0.7.0: [GHSA-8rvc-c42h-gjmq](https://github.com/LFDT-Lockness/cggmp21/security/advisories/GHSA-8rvc-c42h-gjmq) and [GHSA-4rfx-jcfc-7v4p](https://github.com/LFDT-Lockness/cggmp21/security/advisories/GHSA-4rfx-jcfc-7v4p). Each lets one malicious participant rebuild the whole private key. Do not go back to an alpha release, and do not use a key or auxiliary data made with one. `cargo audit` does not report either advisory yet. A dependency update needs a fresh compatibility run. The [capability survey](../../docs/program/capabilities/README.md) records the limited audit coverage and advisory history. The older audit does not establish coverage of this release or its general-threshold extension.

Expected outcomes are successful user-quorum signing and reconstruction, rejection of a single share and duplicated share identities, and verification of signed transaction encodings for chain IDs 1 and 8453. Changed transaction fields must not verify as the original account. Restoring key-share material must not require saved nonces or presignatures. The browser run repeats those transaction checks in WebAssembly and measures cold and warm latency. A deliberate native exploit must show what a reused presignature reveals, while the metadata fixture must reject replay, conflicting concurrent use, stale generations and crash-recovery reuse.

The library has no production refresh support. Restoring a backup or changing authentication cannot invalidate a stolen share. A retained old quorum must still be expected to control the old account. Migration, remaining assets, approvals, and other authorities need separate on-chain work.

The native setup generates four fresh 1536-bit safe primes for each participant, using three worker threads. The in-memory protocol simulator executes the auxiliary protocol and signing rounds one participant state machine at a time. Printed elapsed times are single observations on a shared host, not latency percentiles or device benchmarks. Setup includes all three participants. User-quorum signing begins after the service key package is removed.

The backup probe serializes only long-lived key packages into a temporary memory buffer. It restores those packages and runs a fresh signing session. No nonces, presignatures, key packages, or reconstructed keys are written to disk or printed. The buffer is not an encrypted backup, and the test does not establish memory erasure.

## Commands and review

Pinned commands cover the complete native suite, formatting and Clippy in PR CI. The quorum target has three test functions. Its full signing case shares one parameter-generation run across its related checks to avoid generating unused test keys. [Run the native experiment](verify.md) The [Chromium experiment](browser/README.md) has its own pinned WASM build and replay procedure. The [presignature metadata fixture](../secp256k1_presignatures/README.md) exercises crash, replay and concurrency semantics without storing secret material.

The experiment exercises complete EIP-1559 transaction encodings with synthetic values and chain IDs 1 and 8453. Alloy decodes the signed bytes and recovers the account. CGGMP24 also checks its own signature. These checks do not establish node acceptance, sufficient account balances, fee validity, Base-specific network rules, or asset migration.

The test-only approval target exercises deterministic review comparison for the native-transfer subset of issue #19. [Approval binding](approval-binding.md)

## Native results

The 25 December 2026 Linux x86_64 run with CGGMP24 0.7.0 passed formatting, Clippy with warnings denied, seven approval-binding tests, three quorum tests, and three `tz2` tests. The [result record](evidence/native-results.json) identifies the base commit, platform, compiler, commands, exit codes, dependency lock digest, and output digests. Captured outputs cover [formatting](evidence/format.txt), [Clippy](evidence/clippy.txt), and [tests](evidence/tests.txt).

| Case | Expected and observed outcome | Status |
| --- | --- | --- |
| Device and recovery shares reconstruct without the service share | The reconstructed scalar produces the original public key. A standard k256 signing key signs transactions for both chain IDs. | Passed |
| Device or recovery share alone reconstructs | Reconstruction returns an error. | Passed |
| Duplicate identities or shares from separate DKG keys reconstruct | Reconstruction returns an error. | Passed |
| Each participant alone attempts threshold signing | Each participant returns an error. | Passed |
| Device and recovery shares sign with the service package removed | Both chain transaction encodings decode and recover the original account. | Passed |
| Change the value or chain ID after signing | The changed transaction does not recover the original account. | Passed |
| Restore long-lived user shares from the memory buffer | A new threshold-signing session succeeds without saved nonces or presignatures. | Passed |
| Retain original shares after restoration | The original quorum still reconstructs the private key for the same account. | Passed |

The retained quorum run took 98428 ms for safe-prime generation and 43589 ms for the auxiliary protocol. Its unoptimized signing sessions took 3142 to 5185 ms each. The 24 December run with 0.7.0-alpha.3 used another host, so its times do not compare the versions. These are raw observations under the recorded conditions. They do not choose a presignature policy or predict browser or iPhone latency.

## Native multiexponentiation measurement

Dealerless auxiliary generation already retains CRT data for each signer's own Pedersen modulus, so no separate CRT precomputation was added before measurement. The remaining optional hook is CGGMP24's multiexponentiation table. In the release-mode drill, building those tables for the two user shares took 1959 ms. The estimated in-memory table size was 911472 bytes per share, while the two-share JSON serialization grew from 28047 bytes to 3710699 bytes, about 132.3 times larger. Three optimized signings took 3695 ms, 3730 ms and 3949 ms, no faster than the unoptimized signings in the same run (3381 ms, 3142 ms and 5185 ms). A separate check on the same host alternated six signings of each kind. Its medians were 2313 ms with tables and 2993 ms without, about 23% less. Its output is not retained here. The 0.7.0-alpha.3 run of 24 December showed roughly 25%. These are small samples, not percentile evidence.

That tradeoff is unfavorable for this wallet: a large persistent or export byte increase buys only a modest signing reduction and does not change the browser order of magnitude. The experiment therefore does not enable multiexponentiation tables in the measured default path. CRT data are secret key-share material and must receive the same protection as the rest of the share.

## Browser results

The 25 December 2026 headless Chromium run with CGGMP24 0.7.0 completed participant-level WASM setup, one cold sample, two warm-ups and ten measured samples on Linux x86_64 with 12 logical CPUs. It verified Ethereum and Base signatures, changed-value and changed-chain controls, one-use presignature behavior and the entropy control. The [Chromium experiment](browser/README.md) records the exact phases, controls, raw samples, package hashes and caveats.

Core DKG, safe-prime generation and the auxiliary protocol took 582198.0 ms together in the single setup run, about 10 times the 60-second onboarding target in this serialized local drill. Ten-sample nearest-rank p50/p95 timings were 17588.5/20435.6 ms for Ethereum interactive signing, 17355.6/19432.2 ms for Base interactive signing, 17719.9/21504.0 ms for presignature generation and 1.2/2.0 ms for issue plus combination. The 24 December run with 0.7.0-alpha.3 took 926541.7 ms for the setup and about 18 seconds per signature on another host. These timings do not include network transport or physical phone hardware. They show that neither interactive signing nor presignature generation meets the 3-second returning-authentication target in this setup, while a correctly prepared presignature can be consumed fast enough.

## Presignature safety results

CGGMP24 0.7.0 consumes a presignature when it signs. The type can no longer be cloned or serialized, so code that keeps presignatures in memory cannot reuse one by mistake. Presignatures prepared in advance must usually be stored, and that needs the library's `insecure-possible-presignature-reuse` feature. The protection then depends on the wallet alone.

The shared native test enables that feature and restores the same stored presignatures twice, as a rolled-back database or backup would. Two different messages verify, and the test recovers the quorum private key from them. Version 0.7.0 also changes the nonce for each message, by a hash of the message and the presignature's point `Gamma`. Every signer holds `Gamma`, so any co-signer, for example the service, can undo the change and recover the key. Someone who sees only the two signatures does not have `Gamma`. The library and WASM builds do not enable the feature. The exit binaries are compiled with it, because Cargo adds test dependencies to examples, but they do not use it. The test does not cover a restored virtual machine or process image, which copies presignatures without the library's knowledge.

The separate [presignature metadata fixture](../secp256k1_presignatures/README.md) passed its eleven Python tests. They cover atomic concurrent consumption, exact replay idempotence, changed-payload and changed-path conflicts, crash-before-commit rollback, crash-after-commit burning, strict generation replacement, globally unique presignature identifiers across generations and accounts, restart persistence, destruction without nonce export, malformed inputs and conflicting registration. The fixture is metadata-only and does not erase in-memory secrets, run in a service database, or test distributed stores or power-loss durability.

## Malicious participant checks

The same test covers the two advisories as far as the public API allows:

- **GHSA-4rfx-jcfc-7v4p:** each signer replaces one of its two range proofs with an invalid one. Version 0.7.0 rejects it for either proof. The same probe on 0.7.0-alpha.3 returned a valid signature both times.
- **GHSA-8rvc-c42h-gjmq:** a key share whose service parameters `s` or `t` equal 1 or -1 is refused. Version 0.7.0-alpha.3 accepted all four. The forged proof itself is not tested.

## Presignature latency decision

For a browser secp256k1 path with the 3-second returning-authentication target, the measured policy is conditional use of presignatures. Ordinary interactive signing misses the target by about a factor of six at p50 in the Chromium drill. That factor already covers both signers: the in-memory simulator runs one participant state machine at a time, so each measured time is the aggregate computation of the whole quorum, each party assumed to contribute roughly half. Even perfect network parallelism between device and service could at best halve wall-clock latency, still about a factor of three over target. Presignature generation misses it by a similar factor, so generation cannot start when the user is already waiting. The native multiexponentiation measurement does not close that gap and costs too much serialized data. Local issue plus combination is the only measured operation fast enough for the target.

A production design that uses presignatures must therefore generate them in advance, treat every one as single-use, bind consumption to the account, strictly current device generation, stable request identifier, exact payload digest and derivation path, and commit that binding atomically before any partial signature can be released. A retry of the same request is idempotent, a changed request conflicts, a crash after commit burns the presignature, restoration never contains nonce or presignature secrets, and activation of a newer generation logically destroys older unused inventory. Reuse is not a fallback. If no valid inventory exists, the implementation must either expose the slow interactive path explicitly or report signing unavailable; it must not reuse, persist or weaken the binding of a presignature.

This is an experimental latency decision, not production approval. Presignatures shift computation earlier rather than reducing total computation or energy. The measurements cover only the pinned CGGMP24 implementation with its num-bigint backend; the capability survey lists tsslib's DKLs23 as another secp256k1 threshold ECDSA candidate whose browser latency is unmeasured, and one comparative measurement is worthwhile before presignatures become the plan for issue #15. The size of a safe inventory, background generation scheduling, memory erasure, physical-device cost and distributed transport behavior remain unmeasured.

## Remaining evidence

The separate [EIP-1559 exit experiment](exit/README.md) exercises retained core packages in fresh processes. It reconstructs the exportable key and signs synthetic Ethereum and Base transactions in a runner designed for a private Linux network namespace.

Separate Tezos `tz2` admission evidence for [issue #25](https://github.com/dvkam/kukai/issues/25) exercises a dedicated Tezos secp256k1 key distinct from the EVM key across reveal and transfer threshold signing, negative/tamper controls, recovery and offline independent exit. [Tezos tz2 admission evidence](tz2-admission.md) · [Tezos tz2 exit replay](exit/tz2.md)

The issue stays open until its full acceptance criteria are met. Headless Linux Chromium execution is Run; physical iPhone execution remains Deferred under POC-001. Metadata replay, concurrency and SQLite crash boundaries are Run in the fixture, while service-database rollback behavior, distributed stores, in-memory secret erasure and power-loss durability remain Unrun. Authenticated transport, malicious participants beyond the two checks above, offline participants, protocol release cutoffs, migration and the full G3 exit drill are Unrun. Independent review and production approval of the conditional presignature policy are Deferred. These results do not pass a production gate.
