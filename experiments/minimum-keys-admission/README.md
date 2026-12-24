# Minimum-Keys Admission and Derivation Evidence (P3-01)

Reproducible native admission evidence for [P3-01](../../docs/program/tickets/p3-01.md) (issue #24, decision target `Q-06`) covering the release-1 minimum curve families and chains:

- **Ed25519 (FROST 2-of-3)**: Solana and Tezos `tz1`
- **secp256k1 (CGGMP24 2-of-3)**: Ethereum (chain ID `1`) and Base (chain ID `8453`)

> **Scope caveat**: Chain-native verifier acceptance and simulated coordinator negative tests are **compatibility and protocol-behavior evidence**, not an external cryptographic audit or production admission sign-off. External specialist protocol review, physical reference iPhone measurements, and WebAssembly runs of this admission harness remain open per [`docs/program/poc-scope.md`](../../docs/program/poc-scope.md).

## Derivation Recommendation (`Q-06`)

1. **Keep separate keys across chain families.** Solana (`Ed25519`), Tezos `tz1` (`Ed25519`), and EVM (`secp256k1`) must never share a key across chain families.
2. **Ed25519 (Solana and Tezos `tz1`): one DKG per key.**
   - SLIP-10 defines only hardened derivation for Ed25519; there is no standard threshold-friendly non-hardened Ed25519 HD derivation scheme in `frost-ed25519 3.0.0`.
   - Measured 2-of-3 FROST DKG takes **3.43 ms median** (10.84 ms max across 10 warmed-up samples) and produces a **134-byte** serialized `KeyPackage` and **232-byte** `PublicKeyPackage`, making one DKG per key cheap in both latency and storage.
3. **secp256k1 (Ethereum and Base): share one threshold key across EVM chains with EIP-1559 chain binding, and use one-DKG-per-key reusing shared `AuxInfo` for additional independent secp256k1 accounts.**
   - In `cggmp24 0.7.0-alpha.3`, the expensive one-time setup — 3-party safe primes (**183.3 s**) and `aux_info_gen` (**48.2 s**, **13,357 bytes**) — is **key-independent** and can be combined with multiple `IncompleteKeyShare` cores via `KeyShare::from_parts(core, aux)`.
   - Once `AuxInfo` exists, running a new secp256k1 core DKG takes **3 ms median** (649 bytes without HD) vs **3 ms median** with HD enabled (729 bytes, +80 bytes for chain code) and **0.21 ms** for two SLIP-10 non-hardened child derivations.
   - Non-hardened SLIP-10 HD derivation (`hd-wallet` + `hd-slip10`) carries an isolation hazard verified directly in `tests/admission.rs`: if any single derived child secret key `x_child = x_master + shift` is ever exported alongside the public extended key (master public key + chain code), an attacker recovers `x_master = x_child - shift` and all sibling keys. One core DKG per independent secp256k1 account avoids that blast radius at negligible incremental cost (~3 ms, 649 bytes).
   - Non-hardened SLIP-10 derivation remains technically viable (both interactive signing and presignatures verified) only if unlinkable sub-addresses are explicitly required *and* individual child secret keys are never exported.

## Measured Costs (Native Release Build, Single-Threaded Warmed-Up)

Measured on `Linux 6.8.0-1060-aws x86_64` (4 vCPU Intel Xeon), `rustc 1.100.0 (0ef1bc386 2026-11-09)`, `--release --locked -- --test-threads=1 --nocapture` with one warmup DKG before each timing loop. Raw structured output is committed in [`evidence/native-results.json`](evidence/native-results.json).

| Operation | Measured | Serialized Size | Notes |
| --- | --- | --- | --- |
| Ed25519 FROST 2-of-3 DKG (10 samples) | 3.43 ms median (10.84 ms max) | 134 B `KeyPackage`, 232 B `PublicKeyPackage` | One DKG per key (Solana, Tezos `tz1` separate) |
| secp256k1 CGGMP24 core DKG, no HD (5 samples) | 3 ms median (`[3, 3, 3, 3, 3]` ms) | 649 B `IncompleteKeyShare` | Reusable with shared `AuxInfo` |
| secp256k1 CGGMP24 core DKG, HD enabled (5 samples) | 3 ms median (`[3, 3, 3, 3, 3]` ms) | 729 B `IncompleteKeyShare` (+80 B) | Adds SLIP-10 chain code |
| secp256k1 3-party safe primes (one-time) | 183,307 ms | — | Shared across all secp256k1 keys |
| secp256k1 `aux_info_gen` (one-time) | 48,207 ms | 13,357 B `AuxInfo` | Shared across all secp256k1 keys (`KeyShare`: 14,022 B) |
| secp256k1 interactive signing (Ethereum, Base) | 2,467 ms / 2,369 ms | — | Primary key, Device + Recovery quorum |
| secp256k1 interactive signing (second core DKG) | 2,153 ms | — | Independent secp256k1 key reusing same `AuxInfo` |
| secp256k1 SLIP-10 HD derive (2 paths) | 0.207 ms (207 us) | — | Public shift for `m/0/0` and `m/0/1` |
| secp256k1 HD interactive signing (`m/0/0`) | 2,162 ms | — | Verified against derived Ethereum address |
| secp256k1 HD presignature + partial sign (`m/0/0`) | 2,523 ms | — | Presignature generation; partial combine + tamper test |

## Pinned Implementations, Features, and Protocol Caveats

All dependencies are exact-pinned in [`Cargo.toml`](Cargo.toml) and [`Cargo.lock`](Cargo.lock):

- `frost-ed25519 = "=3.0.0"` (default features)
- `cggmp24 = "=0.7.0-alpha.3"` (`default-features = false`, features: `std`, `backend-num-bigint`, `curve-secp256k1`, `hd-wallet`, `hd-slip10`, `spof`)
- `cggmp24-keygen = "=0.7.0-alpha.3"` (`default-features = false`, features: `hd-wallet`)
- `paillier-zk = "=0.7.0-alpha.3"` (`default-features = false`, features: `std`, `backend-num-bigint`)
- `round-based = "=0.4.1"` (`sim`, `state-machine`)
- `solana-signature = "=3.6.0"` (`verify`)
- `tezos_crypto_rs = "=0.6.0"` (`default-features = false`)
- `alloy-consensus = "=2.6.1"` (`k256`), `alloy-eips = "=2.6.1"`, `alloy-primitives = "=1.7.3"` (`k256`), `k256 = "=0.13.4"` (`ecdsa`)

### Protocol Assumptions and Implementation Departures Requiring External Review

1. **CGGMP24 general-threshold extension**: `cggmp24 0.7.0-alpha.3` documents that its `t-of-n` threshold keygen/signing extension departs from the original `n-of-n` CGGMP24 paper and requires separate cryptographic review.
2. **Reliable broadcast**: `cggmp24` requires either a reliable broadcast transport or its built-in extra echo round (`enforce_reliable_broadcast(true)`, enabled by default). `frost-ed25519` assumes authenticated peer channels and a reliable Round 1 broadcast channel; the wallet transport must provide authenticated envelopes + Round 1 echo-broadcast transcript agreement.
3. **Single-use presignatures**: Reusing a CGGMP24 presignature across two distinct messages leaks the private key (already demonstrated in [`experiments/secp256k1-signing/`](../secp256k1-signing/README.md)).
4. **Alpha status**: `cggmp24 0.7.0-alpha.3` is a pre-release crate; pinning and external review are mandatory before production admission.

## Chain-Native Verification and Negative Controls

Every chain is tested in [`tests/admission.rs`](tests/admission.rs) using a user quorum (Device + Recovery, with Service dropped):

| Chain | Representative Transaction | Chain-Native Verifier | Negative Controls Verified |
| --- | --- | --- | --- |
| Solana | Legacy `SystemProgram::Transfer` message (payer, recipient, blockhash, lamports) | `solana-signature 3.6.0` (`Signature::verify`) | Mutated amount, mutated recipient, replayed blockhash, all-zero / flipped-R / flipped-S / non-canonical `S >= L` malformed signatures, wrong (Tezos) key |
| Tezos `tz1` | U025 unsigned manager transfer (86 B, byte-exact match to [`experiments/tezos-encoding/synthetic.json`](../tezos-encoding/synthetic.json)) with `0x03` generic watermark + BLAKE2b-256 | `tezos_crypto_rs 0.6.0` (`PublicKeyEd25519::verify_signature`) | Missing watermark, wrong watermarks (`0x01`, `0x02`, `0x05`), mutated branch / counter / amount, all-zero / flipped malformed signatures, wrong (Solana) key |
| Ethereum (`chain_id = 1`) | EIP-1559 (`0x02`) signed transaction envelope | `alloy-consensus` + `alloy-eips` EIP-2718 decode & signer recovery + `k256` ECDSA prehash | Cross-chain replay onto Base (`8453`), mutated nonce / value / recipient, flipped `r` / flipped `s` / flipped envelope signature byte, truncated / trailing / bad-type EIP-2718 envelopes, wrong/derived key, tampered presignature partial |
| Base (`chain_id = 8453`) | EIP-1559 (`0x02`) signed transaction envelope | `alloy-consensus` + `alloy-eips` EIP-2718 decode & signer recovery + `k256` ECDSA prehash | Cross-chain replay onto Ethereum (`1`), mutated nonce / value / recipient, flipped `r` / flipped `s` / flipped envelope signature byte, truncated / trailing / bad-type EIP-2718 envelopes, wrong key |

## Malicious Coordinator, Authenticated Broadcast, and Client-Local Address Derivation

- **FROST (`ed25519`)**:
  - Client-local address derivation from each participant's own `KeyPackage` (`verifying_key`) produces identical Solana Base58 addresses and Tezos `tz1` Base58Check addresses across Device, Service, and Recovery without trusting coordinator-supplied addresses.
  - Round 1 broadcast equivocation with a matching equivocated Round 2 share to Party 3 passes Feldman VSS at every participant and silently splits participant group public keys when echo-broadcast verification is disabled (`CoordinatorAttackError::TranscriptPublicKeyMismatch`), and is deterministically rejected before Round 2 (`CoordinatorAttackError::BroadcastEquivocationDetected`) when authenticated Round 1 echo-broadcast transcript hashing is enabled.
  - Spoofed Round 1 sender (`CoordinatorAttackError::InvalidTransportSignature`), tampered Round 2 Feldman VSS share (`CoordinatorAttackError::Frost(frost::Error::InvalidSecretShare { .. })`), Round 1 signing-commitment equivocation, coordinator message substitution, and replayed prior signature shares are all rejected.
- **CGGMP24 (`secp256k1`)**:
  - Client-local EVM address derivation from each participant's own `IncompleteKeyShare::shared_public_key()` produces identical EIP-55 `Address` values across all 3 participants.
  - Driving `round_based::state_machine::wrap_protocol` through an explicit malicious coordinator confirms that Round 1 broadcast equivocation (with `enforce_reliable_broadcast(true)`) and Round 2 unicast Feldman VSS share tampering both cause honest parties to abort and prevent any party from producing a key share.
  - Coordinator message equivocation during threshold signing (different tx hashes fed to Device vs Recovery) produces no valid signature for either message.

## Phase 2 Evidence Reused

- Ed25519 native + Chromium WASM + offline retained-quorum exit: [`experiments/ed25519-signing/`](../ed25519-signing/README.md)
- secp256k1 native + Chromium WASM + presignature store + offline retained-quorum exit: [`experiments/secp256k1-signing/`](../secp256k1-signing/README.md)
- Tezos U025 Octez/Taquito encoding cross-check: [`experiments/tezos-encoding/`](../tezos-encoding/README.md)

## Remaining P3-01 Gaps

- External specialist cryptographic review of `cggmp24 0.7.0-alpha.3` (general-threshold departure) and `frost-ed25519 3.0.0` transport/broadcast assumptions.
- Physical reference iPhone measurements.
- WebAssembly runtime build/run of the combined admission harness (Phase 2 per-curve Chromium WASM benchmarks are reused above).

## Reproduce

```bash
cargo fmt --manifest-path experiments/minimum-keys-admission/Cargo.toml -- --check
cargo clippy --release --manifest-path experiments/minimum-keys-admission/Cargo.toml --locked --all-targets -- -D warnings
cargo test --release --manifest-path experiments/minimum-keys-admission/Cargo.toml --locked -- --test-threads=1 --nocapture
```
