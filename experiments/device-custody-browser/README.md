# Browser Device-Share Storage and Compromise Responses (P3-05)

Reproducible browser-interface custody and compromise-response evidence for [P3-05](../../docs/program/tickets/p3-05.md) (issue #28; obligations 5, 6, 12, 14, 15, 17; G3; DEC-026). All work lives outside production wallet flows and uses temporary synthetic keys only.

The harness compiles a self-contained `frost-ed25519 = "=3.0.0"` Rust core to WebAssembly (`wasm-bindgen 0.2.108`) and executes it inside headless Chromium (Playwright) against real browser **WebCrypto** (non-extractable AES-GCM-256), **IndexedDB** (persisted across a full `page.reload()`), and **WebAuthn CTAP 2.1 PRF** virtual authenticators, verifying signatures through `solana-signature 3.6.0` and `tezos_crypto_rs 0.6.0` (with `0x03` generic watermark + BLAKE2b-256).

> **Scope caveat**: This experiment validates the **browser / WebAssembly** custody storage, lifecycle, compromise-response, and adversarial controls. Physical iOS Secure Enclave / Keychain hardware tests, Swift FFI bindings, real Apple/Google provider account takeover/sync tests, and independent security review remain open and are listed explicitly below.

## Verified Browser Cases

Measured on `Linux x86_64`, `Chromium 156.0.8078.4`, `Python 3.14.4`, `Playwright 1.62.0`, `rustc 1.100.0 (0ef1bc386 2026-11-09)`, `wasm-bindgen 0.2.108`. Raw secret-free output and 20-event trace are committed in [`evidence/browser-results.json`](evidence/browser-results.json).

| Case and obligations | Intervention | Observed result | Status |
| --- | --- | --- | --- |
| Enroll & non-extractable storage · 12, 17 | Generate 2-of-3 FROST Ed25519 group (134 B Device `KeyPackage`), wrap with non-extractable AES-GCM-256 (`extractable=false`) + AAD (`acct-1\|dev-1\|1`) and WebAuthn PRF key, persist to IndexedDB, execute `page.reload()`, unwrap and sign Solana + Tezos `tz1`. | `exportKey('raw', key)` threw `InvalidAccessError` before and after `page.reload()`. Unwrapped share signed and verified on Solana and Tezos `tz1`; mutated Solana payload and missing Tezos `0x03` watermark were rejected. | Passed · [evidence](evidence/browser-results.json) |
| Lock, tamper, replacement passkey & logout · 12(a), 14 | Lock in-memory handle; tamper ciphertext, IV, and AAD generation tag in IndexedDB; try the PRF-wrapped copy with a second passkey and with another salt; log out and delete IndexedDB record. | Lock failed closed; ciphertext/IV/AAD tampering and PRF unwrap with the second passkey or another salt each failed with `DOMException: OperationError`; logout emptied IndexedDB. | Passed · [evidence](evidence/browser-results.json) |
| Single-device compromise & share rotation · 12(b) | Snapshot stolen gen-1 Device share, revoke gen-1, run FROST refresh to gen-2 (same verifying key), store encrypted gen-2 share in IndexedDB, and test an interrupted refresh (`drop_delivery=true`). | Service rejected gen-1 by policy, also under another device name or without one; raw FROST signing with stolen gen-1 Device + gen-2 Service (and gen-2 Recovery) failed cryptographically; interrupted refresh aborted cleanly while gen-2 continued signing. | Passed · [evidence](evidence/browser-results.json) |
| Revocation cutoff order & concurrent sessions · 5, 12(a) | Revoke before, then after Service's irreversible Round-2 signature-share release (two fixed orders, no concurrent interleaving); request a second release; reuse an approval and an open session from before a rotation; open two sessions and replay session 1's Device signature share into session 2. | Revocation before Round-2 release blocked signing; release before revocation completed that single signature while rejecting a second release and subsequent sessions; the old approval and the old session were rejected after the rotation; cross-session signature-share replay failed FROST aggregation. | Passed · [evidence](evidence/browser-results.json) |
| Recovery-quorum re-enrollment, disputes & restore · 6(b), 6(c), 17 | Enforce base delay (`2`), single dispute extension (`max(2, 1+3) = 4`), non-renewal on repeated objection, no restart during a dispute, and extra dispute factor; repair lost Device share from Service + Recovery and rotate to gen-3; restore twice (`3 -> 4 -> 5`) without nonce state. | Early completion, a restart and a missing dispute factor were rejected; repeated objection left deadline at `4`; gen-3 preserved verifying key and rejected stolen gen-2; the stored record held only its eight expected fields; gen-3 and gen-4 failed against gen-5. | Passed · [evidence](evidence/browser-results.json) |
| Adversarial web, service & combined residual · 1, 8, 15(a), 15(b) | Run malicious web alone against a gate that digests the bytes it signs (unapproved payload; second use of an approval or a session ID; high-exposure payload without its own iOS confirmation, also after an earlier confirmed use), with approved controls, compromised Service alone (single-share sign, post-share message substitution), and combined web + Service collusion. | Honest Service signed the approved controls and rejected the unapproved payload, the used approval, the used session ID and the missing iOS confirmation; Service alone failed FROST threshold (`IncorrectNumberOfCommitments`) and message substitution; combined web + Service collusion produced a valid signature on a substituted payload, matching the named Q-01 / Obligation 15(b) / R-22 residual. | Passed (expected residual recorded) · [evidence](evidence/browser-results.json) |
| Trace validation & secret-leakage audit · P3-05 | Validate all 20 emitted events for allowlisted fields, unique non-empty signing `session_id`s, monotonic `seq`/`generation` (`1..5`), and state-transition replay; scan markup, form values, cookies, `localStorage`, `sessionStorage`, every field of the custody IndexedDB database, the browser console and the serialized JSON report for 81 secret share and nonce scalars as hex, base64 or byte lists. First plant 11 synthetic leaks. | `0` schema/monotonicity/transition errors, `0` unexpected page requests, `0` page errors, all 11 planted leaks found, `0` of 81 real secrets found. | Passed · [evidence](evidence/browser-results.json) |

## Known Browser Residuals and Trust Boundaries

- **Policy checks are simulated**: The service gate, the recovery state machine, approvals and iOS confirmations are JavaScript objects in the same page as the device. Their refusals show the intended rule, not isolation between parties. The gate does not authenticate the device name in a request. It binds the message bytes only and checks no web origin, account or chain. The harness decides which payloads need iOS confirmation. A real service must do all of this itself. A malicious web release can still have its own payload approved below the iOS limit (obligation 15(a)). The trace check compares the run with a fixed event list and a small state machine, not with the TLA+ models.
- **Limits of the leak audit**: It reads the page three times after the reload, so it misses a secret that was removed before. It does not search shadow roots, other databases, the Cache API, the URL, script variables or the headers of a request for a served file, and it does not look for the PRF output. Of the console it reads the message text only, not the content of logged objects.
- **`lock()` protects one variable**: The copy in `device_shares` opens with a stored `CryptoKey` and no passkey, so any same-origin script can read the share while the wallet is locked. Only the PRF-wrapped copy needs the passkey, and it gives no protection while the other copy exists.
- **A non-extractable key is readable on disk**: `extractable=false` binds the JavaScript API only. Chromium writes the raw AES key to the profile's IndexedDB files next to the ciphertext, and it can remain there after deletion. A copied browser profile therefore gives the share.
- **Replacement passkey**: Registering a second passkey does not disable the first one. A change of enrolled biometrics was not tested.
- **Unerased old quorum**: After rotation, one old share cannot sign with a current share, but two old shares still sign for the same account.
- **Restore**: The snapshot stays in the same browser, because its wrapping key cannot be exported. Restore from an external backup or on another device was not tested.
- **Same-origin XSS while unlocked**: WebCrypto `extractable=false` prevents exporting raw AES key bytes, but a same-origin script can still invoke the `CryptoKey` handle while the page is open, and unwrapped share bytes enter JS/WASM linear memory during signing.
- **Combined web + service compromise (R-22)**: On any path where the web client holds a device share handle and the service holds the service share without an independent enrolled hardware signer confirming the same digest, both colluding together form a 2-of-3 quorum.
- **Logical deletion vs physical erasure (`A-erase`)**: Deleting IndexedDB records demonstrates logical removal; physical flash/disk erasure remains an explicit assumption.

## What Remains Open for Physical iOS Secure Enclave Hardware and G3

- **Physical iOS Secure Enclave / Keychain validation**: Measuring real Keychain access controls (`kSecAttrAccessibleWhenUnlockedThisDeviceOnly`, `.biometryCurrentSet`), biometric enrollment changes, app reinstall, device lock, and encrypted backup/restore behavior on a physical reference iPhone.
- **Swift FFI bindings**: Integrating the prototype Rust core through Swift bindings outside production wallet flows (browser WebAssembly is integrated here).
- **Real provider account independence**: Testing actual Apple / Google account takeover, reset, and sync reachability (virtual CTAP 2.1 authenticators do not test provider sync).
- **secp256k1 browser custody integration & independent security review**: Extending the browser custody harness to CGGMP24 presignature destruction on compromise/restore and completing external specialist review before any G3 sign-off.

## Reproduce

From the repository root:

```sh
cargo +1.100.0 fmt --manifest-path experiments/device-custody-browser/Cargo.toml -- --check
cargo +1.100.0 clippy --manifest-path experiments/device-custody-browser/Cargo.toml --locked --all-targets -- -D warnings
cargo +1.100.0 test --manifest-path experiments/device-custody-browser/Cargo.toml --locked
bash experiments/device-custody-browser/browser/check.sh
python3 -m unittest discover -s tests -v -p "test_device_custody_browser.py"
```
