# Minimum-Keys Admission and Derivation Evidence (P3-01)

Reproducible native admission evidence for [P3-01](../../docs/program/tickets/p3-01.md) (issue #24, decision target `Q-06`) covering the release-1 minimum curve families and chains:

- **Ed25519 (FROST 2-of-3)**: Solana and Tezos `tz1`
- **secp256k1 (CGGMP24 2-of-3)**: Ethereum (chain ID `1`) and Base (chain ID `8453`)

> **Scope caveat**: Chain-native verifier acceptance and simulated coordinator negative tests are **compatibility and protocol-behavior evidence**, not an external cryptographic audit or production admission sign-off. External specialist protocol review, physical reference iPhone measurements, and WebAssembly runs of this admission harness remain open per [`docs/program/poc-scope.md`](../../docs/program/poc-scope.md).

## Derivation Recommendation (`Q-06`)

1. **Keep separate keys across chain families.** Solana (`Ed25519`), Tezos `tz1` (`Ed25519`), and EVM (`secp256k1`) must never share a key across chain families.
2. **Ed25519 (Solana and Tezos `tz1`): one DKG per key.**
   - SLIP-10 defines only hardened derivation for Ed25519; there is no standard threshold-friendly non-hardened Ed25519 HD derivation scheme in `frost-ed25519 3.0.0`.
   - Measured 2-of-3 FROST DKG takes **5.77 ms median** (20.56 ms max across 10 warmed-up samples) and produces a **134-byte** serialized `KeyPackage` and **232-byte** `PublicKeyPackage`, making one DKG per key cheap in both latency and storage.
3. **secp256k1 (Ethereum and Base): share one threshold key across EVM chains with EIP-1559 chain binding (transactions only: `personal_sign`, EIP-712 data without a `chainId` and EIP-7702 authorizations with chain ID `0` stay valid on both chains), and use one-DKG-per-key reusing shared `AuxInfo` for additional independent secp256k1 accounts.**
   - In `cggmp24 0.7.0`, the expensive one-time setup — 3-party safe primes (**133.7 s**) and `aux_info_gen` (**68.7 s**, **13,357 bytes**) — is **key-independent** and can be combined with multiple `IncompleteKeyShare` cores via `KeyShare::from_parts(core, aux)`. The crate allows this for a fixed group of signers. The CGGMP24 paper assumes fresh auxiliary data per key, so the reuse needs the external review listed below.
   - These are native server figures. The [Phase 2 Chromium run](../secp256k1-signing/browser/README.md) needed 582.2 s for the same setup with 0.7.0, about 10 times the 60-second onboarding target. In both runs the participants' primes were generated in parallel, so that part is close to what one device waits for; the auxiliary protocol ran all three participants on one thread. It is unmeasured on a phone.
   - Once `AuxInfo` exists, running a new secp256k1 core DKG takes **7 ms median** (649 bytes without HD) vs **7 ms median** with HD enabled (729 bytes, +80 bytes for chain code) and **0.36 ms** for two SLIP-10 non-hardened child derivations.
   - Non-hardened SLIP-10 HD derivation (`hd-wallet`) carries an isolation hazard verified directly in `tests/admission.rs`: if any single derived child secret key `x_child = x_master + shift` is ever exported alongside the public extended key (master public key + chain code), an attacker recovers `x_master = x_child - shift` and all sibling keys. One core DKG per independent secp256k1 account avoids that blast radius at ~7 ms of protocol compute and 649 bytes per share. The larger cost is not measured here: every new account needs all three participants online for its DKG, including the user's recovery factor, and a new recovery share that must be stored safely. Whether that means a new backup for the user depends on the recovery design (`Q-02`). HD derivation needs neither, so this recommendation holds only if `Q-02` can absorb that. The same cost applies to every Ed25519 key, for which this harness offers no derivation. Generating a batch of account keys during setup, while all three participants are present anyway, would avoid most of it for a fixed number of accounts; that is not evaluated here.
   - The crate calls the scheme `Slip10`. For secp256k1, non-hardened SLIP-10 child derivation gives the same keys as BIP-32. The master key and chain code come from the DKG, not from a seed.
   - Non-hardened SLIP-10 derivation remains technically viable (both interactive signing and presignatures verified) only if unlinkable sub-addresses are explicitly required *and* individual child secret keys are never exported.

## Measured Costs (Native Release Build, Single-Threaded Warmed-Up)

Measured on 25 December 2026 on `Linux 6.18.58.1-microsoft-standard-WSL2 x86_64` (12 logical CPUs, AMD Ryzen 5 3600, shared with other jobs), `rustc 1.100.0 (0ef1bc386 2026-11-09)`, `--release --locked -- --test-threads=1 --nocapture` with one warmup DKG before each timing loop. The host differs from the earlier run with `cggmp24 0.7.0-alpha.3`, so the two sets of times do not compare the versions. Raw structured output is committed in [`evidence/native-results.json`](evidence/native-results.json).

| Operation | Measured | Serialized Size | Notes |
| --- | --- | --- | --- |
| Ed25519 FROST 2-of-3 DKG (10 samples) | 5.77 ms median (20.56 ms max) | 134 B `KeyPackage`, 232 B `PublicKeyPackage` | One DKG per key (Solana, Tezos `tz1` separate) |
| secp256k1 CGGMP24 core DKG, no HD (5 samples) | 7 ms median (`[8, 7, 7, 6, 6]` ms) | 649 B `IncompleteKeyShare` | Reusable with shared `AuxInfo` |
| secp256k1 CGGMP24 core DKG, HD enabled (5 samples) | 7 ms median (`[7, 6, 6, 7, 7]` ms) | 729 B `IncompleteKeyShare` (+80 B) | Adds SLIP-10 chain code |
| secp256k1 3-party safe primes (one-time) | 133,704 ms | — | Shared across all secp256k1 keys |
| secp256k1 `aux_info_gen` (one-time) | 68,729 ms | 13,357 B `AuxInfo` | Shared across all secp256k1 keys (`KeyShare`: 14,022 B) |
| secp256k1 interactive signing (Ethereum, Base) | 4,326 ms / 5,087 ms | — | Primary key, Device + Recovery quorum |
| secp256k1 interactive signing (second core DKG) | 3,976 ms | — | Independent secp256k1 key reusing same `AuxInfo` |
| secp256k1 SLIP-10 HD derive (2 paths) | 0.362 ms (362 us) | — | Public shift for `m/0/0` and `m/0/1` |
| secp256k1 HD interactive signing (`m/0/0`) | 3,800 ms | — | Verified against derived Ethereum address |
| secp256k1 HD presignature + partial sign (`m/0/0`) | 3,975 ms | — | Presignature generation; partial combine + tamper test |

## Pinned Implementations, Features, and Protocol Caveats

All dependencies are exact-pinned in [`Cargo.toml`](Cargo.toml) and [`Cargo.lock`](Cargo.lock):

- `frost-ed25519 = "=3.0.0"` (default features)
- `cggmp24 = "=0.7.0"` (`default-features = false`, features: `std`, `backend-num-bigint`, `suite-secp256k1`, `hd-wallet`, `spof`)
- `cggmp24-keygen = "=0.7.0"` (`default-features = false`, features: `hd-wallet`)
- `paillier-zk = "=0.7.0"` (`default-features = false`, features: `std`, `backend-num-bigint`)
- `round-based = "=0.4.1"` (`sim`, `state-machine`)
- `solana-signature = "=3.6.0"` (`verify`)
- `tezos_crypto_rs = "=0.6.0"` (`default-features = false`)
- `alloy-consensus = "=2.6.1"` (`k256`), `alloy-eips = "=2.6.1"`, `alloy-primitives = "=1.7.3"` (`k256`), `k256 = "=0.13.4"` (`ecdsa`)

### Protocol Assumptions and Implementation Departures Requiring External Review

1. **CGGMP24 general-threshold extension**: `cggmp24 0.7.0` documents that its `t-of-n` threshold keygen/signing extension departs from the original `n-of-n` CGGMP24 paper and requires separate cryptographic review.
2. **`AuxInfo` reuse across keys**: the crate documentation states that the paper assumes new auxiliary data for each key and that its own reading of the proof makes reuse safe for a fixed group of signers. No independent review of that argument is recorded here.
3. **Reliable broadcast**: `cggmp24` requires either a reliable broadcast transport or its built-in extra echo round (`enforce_reliable_broadcast(true)`, enabled by default). `frost-ed25519` assumes authenticated peer channels and a reliable Round 1 broadcast channel; the wallet transport must provide authenticated envelopes + Round 1 echo-broadcast transcript agreement. Both protocols also require **encrypted** Round 2 peer messages. A coordinator that can read the relayed 2-of-3 Round 2 shares can compute the whole private key. This harness passes them in the clear and does not test that.
4. **Single-use presignatures**: Reusing a CGGMP24 presignature across two distinct messages leaks the private key (already demonstrated in [`experiments/secp256k1-signing/`](../secp256k1-signing/README.md)).
5. **Version**: releases up to `0.7.0-alpha.4` have two critical faults, [GHSA-8rvc-c42h-gjmq](https://github.com/LFDT-Lockness/cggmp21/security/advisories/GHSA-8rvc-c42h-gjmq) and [GHSA-4rfx-jcfc-7v4p](https://github.com/LFDT-Lockness/cggmp21/security/advisories/GHSA-4rfx-jcfc-7v4p). Each lets one malicious participant rebuild the whole private key. This harness used `0.7.0-alpha.3` until 25 December 2026. Because `AuxInfo` is shared, one forged set would expose every key that uses it. `0.7.0` fixes both. `cargo audit` does not report them yet. Pinning and external review remain mandatory before production admission.

## Chain-Native Verification and Negative Controls

Every chain is tested in [`tests/admission.rs`](tests/admission.rs) using a user quorum (Device + Recovery, with Service dropped):

| Chain | Representative Transaction | Chain-Native Verifier | Negative Controls Verified |
| --- | --- | --- | --- |
| Solana | Legacy `SystemProgram::Transfer` message (payer, recipient, blockhash, lamports) | `solana-signature 3.6.0` (`Signature::verify`) | Mutated amount, mutated recipient, replayed blockhash, all-zero / flipped-R / flipped-S / non-canonical `S + L` malformed signatures, wrong (Tezos) key |
| Tezos `tz1` | U025 unsigned manager transfer (86 B, byte-exact match to [`experiments/tezos-encoding/synthetic.json`](../tezos-encoding/synthetic.json)) with `0x03` generic watermark + BLAKE2b-256 | `tezos_crypto_rs 0.6.0` (`PublicKeyEd25519::verify_signature`) | Missing watermark, wrong watermarks (`0x01`, `0x02`, `0x05`), mutated branch / counter / amount, all-zero / flipped / non-canonical `S + L` malformed signatures, wrong (Solana) key |
| Ethereum (`chain_id = 1`) | EIP-1559 (`0x02`) signed transaction envelope | `alloy-consensus` + `alloy-eips` EIP-2718 decode & signer recovery + `k256` ECDSA prehash | Cross-chain replay onto Base (`8453`), mutated nonce / value / recipient, flipped `r` / flipped `s` / flipped envelope signature byte, truncated / trailing / bad-type EIP-2718 envelopes, wrong/derived key, tampered presignature partial |
| Base (`chain_id = 8453`) | EIP-1559 (`0x02`) signed transaction envelope | `alloy-consensus` + `alloy-eips` EIP-2718 decode & signer recovery + `k256` ECDSA prehash | Cross-chain replay onto Ethereum (`1`), mutated nonce / value / recipient, flipped `r` / flipped `s` / flipped envelope signature byte, truncated / trailing / bad-type EIP-2718 envelopes, wrong key |

The replay controls change the blockhash, branch, counter, nonce or chain ID under an old signature. Sending the same signed bytes twice still verifies; only chain state stops that, and it is not tested here.

## Malicious Coordinator, Authenticated Broadcast, and Client-Local Address Derivation

- **FROST (`ed25519`)**:
  - Client-local address derivation from each participant's own `KeyPackage` (`verifying_key`) produces identical Solana Base58 addresses and Tezos `tz1` Base58Check addresses across Device, Service, and Recovery without trusting coordinator-supplied addresses.
  - Round 1 broadcast equivocation with a matching equivocated Round 2 share to Party 3 passes Feldman VSS at every participant and silently splits participant group public keys when echo-broadcast verification is disabled (`CoordinatorAttackError::TranscriptPublicKeyMismatch`), and is deterministically rejected before Round 2 (`CoordinatorAttackError::BroadcastEquivocationDetected`) when authenticated Round 1 echo-broadcast transcript hashing is enabled. Reflecting a participant's own echo back to it is rejected (`CoordinatorAttackError::SenderMismatch`).
  - Spoofed Round 1 sender (`CoordinatorAttackError::InvalidTransportSignature`), tampered Round 2 Feldman VSS share (`CoordinatorAttackError::Frost(frost::Error::InvalidSecretShare { .. })`), Round 1 signing-commitment equivocation, coordinator message substitution, and replayed prior signature shares are all rejected.
- **CGGMP24 (`secp256k1`)**:
  - Client-local EVM address derivation from each participant's own `IncompleteKeyShare::shared_public_key()` produces identical EIP-55 `Address` values across all 3 participants.
  - Driving `round_based::state_machine::wrap_protocol` through an explicit malicious coordinator confirms that Round 1 broadcast equivocation (`Round1NotReliable` with `enforce_reliable_broadcast(true)`, `InvalidDecommitment` one round later without it) and Round 2 unicast Feldman VSS share tampering both cause honest parties to abort and prevent any party from producing a key share.
  - Coordinator message equivocation during threshold signing (different tx hashes fed to Device vs Recovery) produces no valid signature for either message.

## Phase 2 Evidence Reused

- Ed25519 native + Chromium WASM + offline retained-quorum exit: [`experiments/ed25519-signing/`](../ed25519-signing/README.md)
- secp256k1 native + Chromium WASM + presignature store + offline retained-quorum exit: [`experiments/secp256k1-signing/`](../secp256k1-signing/README.md)
- Tezos U025 Octez/Taquito encoding cross-check: [`experiments/tezos-encoding/`](../tezos-encoding/README.md)

## Remaining P3-01 Gaps

- External specialist cryptographic review of `cggmp24 0.7.0` or later (general-threshold departure) and `frost-ed25519 3.0.0` transport/broadcast assumptions.
- Physical reference iPhone measurements.
- WebAssembly runtime build/run of the combined admission harness (Phase 2 per-curve Chromium WASM benchmarks are reused above).

## Reproduce

```bash
cargo fmt --manifest-path experiments/minimum-keys-admission/Cargo.toml -- --check
cargo clippy --release --manifest-path experiments/minimum-keys-admission/Cargo.toml --locked --all-targets -- -D warnings
cargo test --release --manifest-path experiments/minimum-keys-admission/Cargo.toml --locked -- --test-threads=1 --nocapture
```
