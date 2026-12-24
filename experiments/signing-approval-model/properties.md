# Signing authorization and approval-binding properties, version 1

This PoC covers service-assisted signing (Path S) in obligations 1, 4, 5, 7, 12(a), 15(a), 15(b), and 17. It complements the bounded recovery timing check in `experiments/recovery-model/` and the offline policy engine + canonical byte decoder in `experiments/signing_policy/`. [Frozen source obligations](../../docs/program/verification/initial-obligations-v0.1.json) · [Review policy](../../docs/program/verification/review-policy.md) · [Issue #21](https://github.com/dvkam/kukai/issues/21)

## Assumptions

- `A-crypto`: SHA3-256 approval digests (`kukai-signing-policy-v1`) and HMAC-SHA3-256 enrolled-device authenticators (`kukai-ios-confirm-v1`) are collision-resistant and unforgeable.
- `A-signer`: The honest signer service enforces its verification guards (`verify_decoded_approval`), single-use consumption, revocation state, and device generation checks before releasing signing material.
- `A-client`: The honest reviewing client derives structured fields from canonical `payload_bytes` (`decoder.py`) and displays the exact decoded recipient, amount, and payload bound into the approval digest.

## Required safety invariants

| Property | Source obligation | Required invariant |
| --- | --- | --- |
| SIGN-OBL-1 | 1 | Every signature released by the signer corresponds to an authorized approval from a non-revoked device at the current device generation. |
| SIGN-OBL-4 | 4 | An approval is consumed at most once (`releaseCount <= 1`); replaying or reusing an approval across requests is impossible. |
| SIGN-OBL-5 | 5 | Revoking the approving web device (or enrolled iOS device for iOS-gated requests) or advancing device generation before irreversible release prevents signature release. |
| SIGN-OBL-7 | 7 | Chain, destination, amount, and payload bytes at release equal the exact values displayed to the user at approval time. |
| SIGN-OBL-12A | 12(a) | A revoked web device cannot issue a new approval (`~approvedAfterRevoke`). |
| SIGN-OBL-15A | 15(a) | Every released signature matches the approved digest across chain, payload, displayed review, simulation block, selection epoch, device generation, approval lifetime (`reviewedAt <= now < expiresAt`), and simulation freshness (`now - simTime <= SimMaxAge`). |
| SIGN-OBL-15B | 15(b) | Whenever `requiresIos = TRUE`, release occurs only if a non-revoked enrolled iOS device confirmed the exact same approval digest at the current device generation. |
| SIGN-OBL-17 | 17 | Device generation is monotonically non-decreasing (`gen >= prevGen`) and stale-generation approvals cannot release. |

## Bounds and scope

All eight properties are safety invariants checked exhaustively by TLC within:

- One active signing request in flight (allowing re-approval on payload change before release), with `requiresIos \in BOOLEAN` explored across both initial states.
- Logical ticks `now \in 0..4`, `ApprovalLifetime = 2`, `SimMaxAge = 2`.
- Selection epochs `1..2`, device generations `1..2`, chain IDs `{1, 2}`, payload/review variants `{1, 2}`, and simulation blocks `{1, 2}`.
- No fairness assumption; a request may expire, drift, or be revoked without releasing.

## Deliberate mutations and assumption breaks

Eleven deliberate mutations each remove or invert one guard in `SigningApproval.tla` (`skip_payload_binding`, `skip_ios_digest_binding`, `allow_replay`, `allow_post_revoke_approve`, `ignore_web_revocation`, `ignore_ios_revocation`, `ignore_gen_check`, `allow_gen_rollback`, `ignore_epoch_switch`, `ignore_expiry`, `ignore_stale_sim`) and must produce a counterexample to their named invariant with verified final-state predicates.

Two separate assumption-break attacker cases demonstrate the predeclared residuals in `initial-obligations-v0.1.json`:

- `break_A_signer`: A compromised signer adds a unilateral release transition bypassing approval and iOS checks, violating `SIGN-OBL-1` (Obligation 1 / 15(b) residual, R-22).
- `break_A_client`: A malicious web client displays payload `2` while binding payload `1` on a below-limit (`requiresIos = FALSE`) request, violating `SIGN-OBL-7` (Obligation 7 / 15(a) residual, R-22).

## Limits and open items

This is a bounded TLC exploration, not an unbounded proof. Multi-session concurrency, symbolic Dolev-Yao network attackers (Tamarin / ProVerif cross-check), cryptographic proofs of threshold schemes (Obligation 3), recovery liveness, and independent specialist review remain open under issue #21. Owner `dvkam` retains all architecture and gate decisions.
