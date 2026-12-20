# Signing policy and transaction conformance suite

This conformance experiment implements the typed request contracts, policy precedence rules, refusal rules, chain capability gates, and canonical approval binding for issue #19 (P2-08). Q-31 and owner policy acceptance remain open. [Issue #19](https://github.com/dvkam/kukai/issues/19) · [Plan sections 5 and 6](../../docs/program/program-plan-v0.5.1.md) · [Token amount conformance](../token_amounts/README.md) · [EVM native approval binding](../secp256k1-signing/approval-binding.md) · [Tezos encoding vectors](../tezos-encoding/README.md)

## Policy precedence

When a request overlaps multiple categories, `classify_request` assigns the highest-severity category:

1. `eip7702_authorization`: any transaction carrying EIP-7702 authorizations, regardless of immediate value or calldata.
2. `grant`: ERC-20 `approve`, NFT `approve`/`setApprovalForAll`, EIP-712 `Permit` / Permit2 (including structurally disguised permit payloads under renamed `primaryType` values), SPL `Approve` / `SetAuthority`, FA2 `update_operators`, and Tezos delegations.
3. `typed_message`: non-permit EIP-712 typed messages.
4. `transfer`: native transfers, token transfers (delegated to `experiments.token_amounts.policy.token_amount`), and Tezos reveals.
5. `unknown_contract_call`: contract calls outside known transfer/grant shapes.
6. `arbitrary_payload`: EVM `personal_sign` UTF-8 text, Tezos `0x05` Micheline-packed data, and Solana UTF-8 or `\xffsolana offchain` v0 messages.

## Refusal and confirmation rules

- **iOS confirmation (DEC-026)**: every `eip7702_authorization`, every `grant` (regardless of immediate transfer value), durable-nonce Solana transactions, native transfers above `web_native_limit_units`, and unknown calls allowed under a positive `no_simulation_native_limit_units` require an iOS confirmation matching the exact approval digest.
- **EIP-712**: domain `chainId` must match the connected chain ID; malicious bidi/control metadata refuses; permit-shaped messages promote to `grant`.
- **Grants**: unlimited grants (`>= 2**255` on EVM, `setApprovalForAll(true)`, `u64::MAX` on SPL, `SetAuthority`, FA2 `add_operator`, DAI `allowed: true`) to spenders outside the curated list refuse unless per-dApp opt-in is enabled.
- **EIP-7702**: cross-chain `chainId == 0` refuses; uncurated delegates refuse by default; zero-address revocation warns and still requires iOS confirmation and simulation.
- **Solana durable nonce**: allowed only when `nonce_authority == active_context.account`, marked `"does not expire"`, and requires iOS confirmation; foreign nonce authorities refuse.
- **Tezos protocol gating (DEC-019 / DEC-027)**: two independent providers must agree on protocol hash, block hash (matching simulation), `tz5_account_enable`, `tz4_reveal_proof_required`, and admitted source prefixes. Transfers or grants targeting `tz5` refuse when `tz5_account_enable` is false; `tz4` reveals refuse without a non-zero 96-byte proof of possession; unadmitted source account types refuse.
- **Simulation & provider agreement**: two distinct providers must agree on chain, account, `sha3_256(payload_bytes)`, block hash, block number, result hash, and status, within `max_simulation_age_secs`. Failed, stale, disagreeing, or post-simulation state-changed evidence refuses. Missing simulation refuses for transfers, grants, and EIP-7702, and refuses for unknown calls above `no_simulation_native_limit_units` (default `0`, denominated in native base units without assuming token price or decimals).
- **Arbitrary payloads**: refuse raw 32-byte binary or hex hashes, non-UTF-8 bytes (EVM/Solana), non-`0x05` Tezos payloads, and any byte sequence that parses as a transaction on EVM, Tezos, or Solana.

## Canonical approval binding

`compute_approval_digest` applies FIPS 202 SHA3-256 over `kukai-signing-policy-v1\x00`, length-prefixed category, chain family, chain ID, active account, exact raw payload bytes, 32-byte simulation block hash and result hash, 4-byte rendering version, 32-byte session ID, and 8-byte big-endian device generation, selection epoch, `reviewed_at`, `expires_at`, plus 1-byte `requires_ios`. `verify_approval` re-runs validation at `now` (`reviewed_at <= now < expires_at`) and rejects any drift in chain, account, bytes, simulation block/result, selection epoch (including switching away and back), renderer, session, device generation, or missing iOS confirmation.

## Conformance inventory and replay

The versioned inventory lives in [inventory.json](inventory.json) (47 cases across Ethereum, Base, Solana, and Tezos). Run the offline suite from the repository root:

```sh
python -m unittest discover -s tests -p test_signing_policy.py -v
```
