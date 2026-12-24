# Bounded signing authorization and approval-binding check

TLC explores one service-assisted signing request (Path S) across ordinary and iOS-gated approvals, context switches, device revocations, generation bumps, payload/chain/simulation drift, approval expiry, and replay attempts. The property list defines seven safety invariants derived from obligations 1, 4, 5, 7, 12(a), 15(a), 15(b), and 17. [Properties and bounds](properties.md) · [Signing policy and decoder](../signing_policy/README.md) · [Issue #21](https://github.com/dvkam/kukai/issues/21)

The finite model uses logical ticks `0..4`, `ApprovalLifetime = 2`, `SimMaxAge = 2`, selection epochs `1..2`, device generations `1..2`, chain IDs `{1, 2}`, payload variants `{1, 2}`, and simulation blocks `{1, 2}`, exploring both `requiresIos = FALSE` and `requiresIos = TRUE` from `Init`. There is no fairness assumption.

| Case | Category | Expected and observed | Status and evidence |
| --- | --- | --- | --- |
| Unmodified model | Baseline | TLC exhausted all 6,179 distinct reachable states with zero violations of `TypeOK` and all seven safety invariants. | Bounded check passed · [log](evidence/baseline.txt) |
| Ordinary release | Witness | A below-limit web request (`requiresIos = FALSE`) reaches release without iOS confirmation. | Witness found · [trace](evidence/ordinary_release_witness.txt) |
| iOS-gated release | Witness | An iOS-gated request (`requiresIos = TRUE`) reaches release after enrolled iOS confirmation on the same digest and generation. | Witness found · [trace](evidence/ios_gated_release_witness.txt) |
| Skip payload binding | Mutation | Omitting `reqPayload = approved.payload` lets a mutated payload release. `OBL7_ApprovalBinding` detects it. | Mutation detected · [trace](evidence/skip_payload_binding.txt) |
| Skip iOS check | Mutation | Omitting the iOS confirmation guard lets an iOS-gated request release without iOS. `OBL15B_IosConfirmation` detects it. | Mutation detected · [trace](evidence/skip_ios_check.txt) |
| Allow replay | Mutation | Relaxing single-use consumption (`releaseCount < 2`) lets one approval release twice. `OBL4_NoReplayOrConfusion` detects it. | Mutation detected · [trace](evidence/allow_replay.txt) |
| Ignore web revocation | Mutation | Omitting `~webRevoked` lets a revoked web device's approval release. `OBL1_AuthorizedRelease` detects it. | Mutation detected · [trace](evidence/ignore_web_revocation.txt) |
| Ignore iOS revocation | Mutation | Omitting `~iosRevoked` lets a revoked iOS device's confirmation release. `OBL5_RevocationCutoff` detects it. | Mutation detected · [trace](evidence/ignore_ios_revocation.txt) |
| Ignore epoch switch | Mutation | Omitting `epoch = approved.epoch` lets an approval release after account/network switch. `OBL15A_DisplayedDigestBinding` detects it. | Mutation detected · [trace](evidence/ignore_epoch_switch.txt) |
| Ignore expiry | Mutation | Omitting `now < approved.expiresAt` lets an expired approval release while simulation is still fresh. `OBL15A_DisplayedDigestBinding` detects it. | Mutation detected · [trace](evidence/ignore_expiry.txt) |
| Ignore stale simulation | Mutation | Omitting `now - reqSimTime <= SimMaxAge` lets a valid approval release after simulation staleness. `OBL15A_DisplayedDigestBinding` detects it. | Mutation detected · [trace](evidence/ignore_stale_sim.txt) |
| Break `A-signer` | Residual | Compromised signer skips iOS confirmation on `requiresIos = TRUE`; violates `OBL15B_IosConfirmation` (matches Obligation 15(b) residual, R-22). | Expected residual demonstrated · [trace](evidence/break_A_signer.txt) |
| Break `A-client` | Residual | Malicious web client displays payload `2` while binding payload `1` on a below-limit transfer; violates `OBL7_ApprovalBinding` (matches Obligation 7 / 15(a) residual, R-22). | Expected residual demonstrated · [trace](evidence/break_A_client.txt) |

## Recorded-trace conformance and caller byte decoding

In addition to TLC state-space exploration, `check.py` executes four concrete scenarios through the canonical chain byte decoder (`experiments/signing_policy/decoder.py`) and offline policy engine (`experiments/signing_policy/policy.py`), maps each execution to TLA+ actions (`Approve`, `IosConfirm`, `SwitchEpoch`, `BumpGen`, `Release`, `ReleaseRefused`), and validates every transition against the model invariants.

## Replay

From the repository root, run with Python 3.12 and Java (downloads and verifies checksum-pinned TLA+ tools v1.7.4, checks the retained archive digests in [run.json](evidence/run.json), replays all 13 TLC cases, and runs recorded-trace conformance):

```sh
python experiments/signing-approval-model/check.py
```

Trusted components include TLC v1.7.4, its fingerprint-based state storage, the JVM, and the model-to-policy interpretation. Unbounded proofs, symbolic Tamarin / ProVerif protocol cross-checks, multi-session concurrency, and independent specialist review remain open under issue #21.
