# Signing policy and transaction conformance suite

This conformance experiment implements the typed request contracts, policy precedence rules, refusal rules, chain capability gates, and canonical approval binding for issue #19 (P2-08). Q-31 and owner policy acceptance remain open. [Issue #19](https://github.com/dvkam/kukai/issues/19) · [Plan sections 5 and 6](../../docs/program/program-plan-v0.5.1.md) · [Token amount conformance](../token_amounts/README.md) · [EVM native approval binding](../secp256k1-signing/approval-binding.md) · [Tezos encoding vectors](../tezos-encoding/README.md)

## Policy precedence

When a request overlaps multiple categories, `classify_request` assigns the highest-severity category:

1. `eip7702_authorization`: any transaction carrying EIP-7702 authorizations, regardless of immediate value or calldata.
2. `grant`: ERC-20 `approve`, NFT `approve`/`setApprovalForAll`, EIP-712 `Permit` / Permit2 (`PermitSingle`, `PermitBatch`, `PermitTransferFrom`, `PermitBatchTransferFrom`, witness variants, and structurally disguised `details` / `permitted` payloads under renamed `primaryType` values), SPL `Approve` / `SetAuthority`, FA2 `update_operators`, and Tezos delegations.
3. `typed_message`: non-permit EIP-712 typed messages.
4. `transfer`: native transfers, token transfers (delegated to `experiments.token_amounts.policy.token_amount`), and Tezos reveals.
5. `unknown_contract_call`: contract calls outside known transfer/grant shapes.
6. `arbitrary_payload`: EVM `personal_sign` UTF-8 text, Tezos `0x05` Micheline-packed data, and Solana UTF-8 or `\xffsolana offchain` v0 messages.

## Refusal and confirmation rules

- **iOS confirmation (DEC-026)**: every `eip7702_authorization`, every `grant` (regardless of immediate transfer value), durable-nonce Solana transactions, native transfers above `web_native_limit_units`, token transfers above `web_token_limits` (default `0`), transactions whose network cost can exceed `web_network_cost_limits`, transfers whose simulation reports `detected_token_or_authority_effect`, undecoded Tezos `0x05` Micheline payloads, and every unknown contract call require an enrolled-device HMAC-SHA3-256 `IosConfirmation` bound to `device_id`, `device_generation`, and the exact approval digest.
- **Network cost**: the review warns `high_network_cost` and requires iOS when the signed bytes allow a cost above `web_network_cost_limits`. It asks for confirmation and never refuses. It reads the facts from `decoder.py`, so it only works through `evaluate_decoded_request`. The cost is `gas_limit * max_fee_per_gas` on EVM (default limit 0.002 ETH) and the fee plus `storage_limit * 250` mutez on Tezos (default limit 1 XTZ). A missing limit counts as 0, so any cost needs iOS. Solana needs no limit: its base fee is fixed at 5,000 lamports per signature, and the decoder refuses a transfer that also carries a priority fee instruction. The L1 data fee on Base is not part of the signed bytes, so this rule cannot cover it.
- **Address validation**: EVM addresses require exact `0x` + 40 hex chars (`fullmatch`); Tezos addresses (`tz1`–`tz5`, `KT1`) require exact 36-char Base58Check decoding with valid 3-byte prefix and double-SHA256 checksum; Solana addresses require Base58 decoding to exact 32-byte public keys.
- **EIP-712**: domain `chainId` must match the connected chain ID; malicious control, bidi, and invisible format characters (`U+061C`, `U+200B`–`U+200F`, `U+202A`–`U+202E`, `U+2060`–`U+2069`, `U+FEFF`) refuse; decoded message contents are surfaced in `display["message"]`; permit-shaped, nested-permit, and authority-delegating messages (EIP-3009 `TransferWithAuthorization`, operator grants, Seaport, Safe) promote to `grant` (failing closed until a decoder exists).
- **Grants**: amount-bearing grants (`erc20_approve`, `spl_approve`, EIP-712 permits including Permit2 `details` and `permitted` single/batch shapes) fail closed (`missing_grant_amount`) if no decoded amount is present, refuse stray EIP-712 fields on on-chain grants (`unexpected_eip712_fields`), and refuse (`contradictory_grant_fields`) when request fields conflict with permit fields or combine `allowed` with numeric amounts or revocation with any non-zero/unlimited amount. Unlimited grants (`>= 2**255` on EVM, `>= 2**160 - 1` on Permit2 AllowanceTransfer `details`, `setApprovalForAll(true)`, exact `u64::MAX` on SPL, `SetAuthority`, FA2 `add_operator`, DAI `allowed: true`, `PermitForAll`) to spenders outside the curated list refuse unless `(chain_id, dapp_origin)` is explicitly present in `unlimited_unknown_spender_opt_in_origins`. Note on Solana SPL: only exact `u64::MAX` is treated as unlimited (`u64::MAX - 1` to an unknown spender warns `unknown_spender` and requires iOS), and SPL `Revoke` (which has no delegate/spender address) is not yet modeled separately (a revocation without a spender refuses as `invalid_grant_spender`).
- **EIP-7702**: cross-chain `chainId == 0` refuses; uncurated delegates refuse by default; zero-address revocation warns and still requires iOS confirmation and simulation; combining EIP-7702 authorizations with grants, token transfers, unknown contract calls, or typed data refuses (`eip7702_combined_request_unsupported`) until composed evaluation is implemented.
- **Solana durable nonce**: allowed only when `nonce_authority == active_context.account`, marked `"does not expire"`, and requires iOS confirmation; foreign nonce authorities refuse.
- **Tezos protocol gating (DEC-019 / DEC-027)**: two independent providers must agree on protocol hash, block hash (matching simulation), `tz5_account_enable`, `tz4_reveal_proof_required`, `allow_tz4_delegate_enable`, and admitted source prefixes. `tz5_account_enable` gates both manager operation sources and destinations/spenders; `tz5` delegations always refuse (`tz5_delegate_not_allowed`) even when `tz5_account_enable` is true; `tz4` delegations require `allow_tz4_delegate_enable`; `tz4` reveals check non-zero 96-byte proof presence offline while cryptographic BLS12-381 verification runs in the agreed two-provider U025 node simulation (`display["tz4_proof_verification"] = "structural_96b_and_node_simulation"`); non-BLS reveals carrying a proof refuse (`unexpected_reveal_proof_for_non_bls`); unadmitted source account types refuse.
- **Simulation & provider agreement**: two distinct providers must agree on chain, account, `sha3_256(payload_bytes)`, block hash, block number, result hash, and status, within `max_simulation_age_secs`. Failed, stale, disagreeing, or post-simulation state-changed evidence refuses. Missing simulation refuses for transfers, grants, and EIP-7702, and refuses for unknown calls above `no_simulation_native_limit_units` (default `0`, denominated in native base units without assuming token price or decimals).
- **Arbitrary payloads**: refuse raw 32-byte binary hashes (non-UTF-8 or non-printable) and 64-hex hashes (while allowing 32-byte readable UTF-8 text), hidden/bidi/control characters (`U+061C`, `U+200B`–`U+200F`, `U+202A`–`U+202E`, `U+2060`–`U+2069`, `U+FEFF`), non-UTF-8 bytes (EVM/Solana), malformed/non-`0x05` Tezos Micheline payloads (valid `0x05` undecoded Micheline warns `undecoded_micheline`, surfaces `undecoded_hex`, and requires iOS confirmation), malformed Solana off-chain v0 frames, and any byte sequence that parses as a transaction on EVM, Tezos (including `0x03` watermarked ops and raw unsigned manager ops `0x6b`–`0x70`, `0x72`, `0x73` with curve tag `0x00`–`0x04`), or Solana.

## Canonical approval binding and caller contract

- **Caller decoding contract**: `policy.py` itself does not decode raw chain transaction bytes. The canonical caller byte decoder in [decoder.py](decoder.py) (`decode_chain_payload`, `build_request_from_bytes`, `verify_request_matches_bytes`, `evaluate_decoded_request`, `verify_decoded_approval`) implements strict EVM (EIP-1559, EIP-7702, ERC-20/NFT calldata), Tezos (U025 unsigned transaction/reveal/delegation), and Solana (legacy/v0 System Transfer, `AdvanceNonceAccount`, SPL `Approve`/`SetAuthority`) decoding and verifies every declared `SigningRequest` field against `payload_bytes` before calling `evaluate_request` or `verify_approval`. EIP-712 kinds refuse (`eip712_not_decoded`): the signed digest depends on `types`, which `SigningRequest` does not carry. Decoded values without a request field (fees, token contract and account, raw call data) appear in `display["decoded"]`. The [bounded signing-approval model](../signing-approval-model/README.md) validates recorded traces from this decoder + policy stack against the TLA+ protocol state machine for issue #21.
- **Digest (`kukai-signing-policy-v1`)**: `compute_approval_digest` applies FIPS 202 SHA3-256 over `kukai-signing-policy-v1\x00`, length-prefixed category, chain family, chain ID, active account, exact raw payload bytes, `sha3_256(canonical_json({"kind", "warnings", "display"}))`, 32-byte simulation block hash and result hash, 4-byte rendering version, 32-byte session ID, and 8-byte big-endian device generation, selection epoch, `reviewed_at`, `expires_at`, plus 1-byte `requires_ios`. `verify_approval` re-runs validation at `now` (`reviewed_at <= now < expires_at`) and rejects any drift in chain, account, bytes, reviewed display/recipient/amount, simulation block/result, selection epoch (including switching away and back), renderer, session, device generation, or missing/unauthenticated iOS confirmation.
- **Effective lifetime vs simulation freshness**: for operations that require simulation, approval usability is bounded by `min(expires_at, simulated_at + max_simulation_age_secs)` (default 30s) because stale simulations are refused and refreshed simulations produce new block/result hashes requiring re-approval. `max_approval_lifetime_secs` (120s) is the upper bound for non-simulated approvals (off-chain EIP-712 permits and arbitrary payloads) and the hard cap on `expires_at - reviewed_at`.
- **Relationship to #71 (`kukai-approval-binding-v1`)**: #21 should build on `kukai-signing-policy-v1` as the canonical multi-chain approval digest because it supports EVM, Solana, and Tezos, binds the reviewed display/warnings/kind, and binds `requires_ios`. [EVM native approval binding](../secp256k1-signing/approval-binding.md) (`kukai-approval-binding-v1`, #71) remains the EVM-only Alloy byte-decoding reference vector.

## Conformance inventory and replay

The versioned, executable inventory lives in [inventory.json](inventory.json) (59 cases across Ethereum, Base, Solana, and Tezos; every case is executed by `test_inventory_cases_execute_and_match_expectations` using faithful chain byte vectors including `experiments/tezos-encoding/synthetic.json`). Run the offline suite from the repository root:

```sh
python -m unittest discover -s tests -p test_signing_policy.py -v
```

### Empirical conformance outcomes (59/59 cases)

| Case | Chain | Operation | Expected | Actual | Reason | iOS |
| --- | --- | --- | --- | --- | --- | --- |
| `PRECEDENCE-01` | ethereum | `eip7702_over_transfer` | `allow` | `allow` | `ok` | yes |
| `PRECEDENCE-02` | ethereum | `eip712_disguised_permit_over_typed_message` | `refuse` | `refuse` | `unlimited_grant_unknown_spender` | no |
| `EIP712-01` | ethereum | `typed_message_valid` | `allow` | `allow` | `ok` | no |
| `EIP712-02` | ethereum | `typed_message_chain_id_mismatch_base` | `refuse` | `refuse` | `eip712_domain_chain_id_mismatch` | no |
| `EIP712-03` | ethereum | `typed_message_malicious_bidi_metadata` | `refuse` | `refuse` | `malicious_metadata` | no |
| `GRANT-01` | ethereum | `erc20_approve_bounded_curated` | `allow` | `allow` | `ok` | yes |
| `GRANT-02` | ethereum | `erc20_approve_unlimited_unknown_refused` | `refuse` | `refuse` | `unlimited_grant_unknown_spender` | no |
| `GRANT-03` | ethereum | `erc20_approve_unlimited_unknown_dapp_opt_in` | `allow_with_warnings` | `allow_with_warnings` | `ok` | yes |
| `GRANT-04` | ethereum | `nft_set_approval_for_all_unknown_refused` | `refuse` | `refuse` | `unlimited_grant_unknown_spender` | no |
| `GRANT-05` | ethereum | `nft_set_approval_for_all_revoke` | `allow` | `allow` | `ok` | yes |
| `GRANT-06` | base | `eip712_permit2_batch_unlimited_unknown_refused` | `refuse` | `refuse` | `unlimited_grant_unknown_spender` | no |
| `GRANT-07` | base | `eip712_permit_bounded_curated` | `allow` | `allow` | `ok` | yes |
| `GRANT-08` | base | `eip712_permit2_transfer_from_unlimited_unknown_refused` | `refuse` | `refuse` | `unlimited_grant_unknown_spender` | no |
| `GRANT-09` | base | `eip712_permit2_batch_transfer_from_unlimited_unknown_refused` | `refuse` | `refuse` | `unlimited_grant_unknown_spender` | no |
| `GRANT-10` | ethereum | `eip712_renamed_permit2_permitted_disguised_refused` | `refuse` | `refuse` | `unlimited_grant_unknown_spender` | no |
| `GRANT-11` | ethereum | `erc20_approve_missing_amount_refused` | `refuse` | `refuse` | `missing_grant_amount` | no |
| `GRANT-12` | ethereum | `unlimited_grant_other_origin_not_opted_in_refused` | `refuse` | `refuse` | `unlimited_grant_unknown_spender` | no |
| `EIP7702-01` | ethereum | `eip7702_curated_delegate` | `allow` | `allow` | `ok` | yes |
| `EIP7702-02` | ethereum | `eip7702_cross_chain_zero_refused` | `refuse` | `refuse` | `eip7702_cross_chain_refused` | no |
| `EIP7702-03` | base | `eip7702_unknown_delegate_refused` | `refuse` | `refuse` | `eip7702_unknown_delegate` | no |
| `EIP7702-04` | base | `eip7702_zero_address_revocation` | `allow_with_warnings` | `allow_with_warnings` | `ok` | yes |
| `EVM-AMBIGUITY-01` | base | `recipient_known_only_on_ethereum_warns` | `allow_with_warnings` | `allow_with_warnings` | `ok` | no |
| `EVM-AMBIGUITY-02` | ethereum | `request_chain_mismatch_base_refused` | `refuse` | `refuse` | `chain_id_mismatch` | no |
| `SOL-01` | solana | `ordinary_transfer_valid` | `allow` | `allow` | `ok` | no |
| `SOL-02` | solana | `durable_nonce_self_authority_warns_does_not_expire` | `allow_with_warnings` | `allow_with_warnings` | `ok` | yes |
| `SOL-03` | solana | `durable_nonce_foreign_authority_refused` | `refuse` | `refuse` | `durable_nonce_foreign_authority` | no |
| `SOL-04` | solana | `spl_approve_bounded_curated` | `allow` | `allow` | `ok` | yes |
| `SOL-05` | solana | `spl_approve_u64_max_unknown_refused` | `refuse` | `refuse` | `unlimited_grant_unknown_spender` | no |
| `SOL-06` | solana | `spl_set_authority_unknown_refused` | `refuse` | `refuse` | `unlimited_grant_unknown_spender` | no |
| `SOL-07` | solana | `invalid_non_32byte_solana_address_refused` | `refuse` | `refuse` | `invalid_recipient_address` | no |
| `XTZ-01` | tezos | `tz1_to_tz5_disabled_by_protocol_refused` | `refuse` | `refuse` | `tz5_disabled_by_protocol` | no |
| `XTZ-02` | tezos | `tz1_to_tz5_enabled_by_protocol_allowed` | `allow` | `allow` | `ok` | yes |
| `XTZ-03` | tezos | `tz4_reveal_missing_proof_refused` | `refuse` | `refuse` | `missing_or_invalid_tz4_proof` | no |
| `XTZ-04` | tezos | `tz4_reveal_proof_presence_and_node_simulation_admitted` | `allow` | `allow` | `ok` | no |
| `XTZ-05` | tezos | `tz5_owned_source_unadmitted_refused` | `refuse` | `refuse` | `unadmitted_tezos_source_type` | no |
| `XTZ-06` | tezos | `fa2_update_operators_unknown_refused` | `refuse` | `refuse` | `unlimited_grant_unknown_spender` | no |
| `XTZ-07` | tezos | `protocol_capability_provider_disagreement_refused` | `refuse` | `refuse` | `provider_disagreement` | no |
| `XTZ-08` | tezos | `tz5_admitted_source_disabled_by_protocol_refused` | `refuse` | `refuse` | `tz5_disabled_by_protocol` | no |
| `XTZ-09` | tezos | `tz4_delegation_disabled_by_protocol_refused` | `refuse` | `refuse` | `tz4_delegate_disabled_by_protocol` | no |
| `XTZ-10` | tezos | `tz5_delegation_even_when_tz5_enabled_refused` | `refuse` | `refuse` | `tz5_delegate_not_allowed` | no |
| `XTZ-11` | tezos | `tz1_non_bls_reveal_with_proof_refused` | `refuse` | `refuse` | `unexpected_reveal_proof_for_non_bls` | no |
| `XTZ-12` | tezos | `invalid_base58check_address_refused` | `refuse` | `refuse` | `invalid_active_account` | no |
| `SIM-01` | ethereum | `simulation_failed_refused` | `refuse` | `refuse` | `simulation_failed` | no |
| `SIM-02` | ethereum | `simulation_stale_refused` | `refuse` | `refuse` | `stale_simulation` | no |
| `SIM-03` | ethereum | `simulation_provider_disagreement_refused` | `refuse` | `refuse` | `provider_disagreement` | no |
| `SIM-04` | ethereum | `state_changed_after_simulation_refused` | `refuse` | `refuse` | `state_changed_after_simulation` | no |
| `SIM-05` | ethereum | `unknown_call_missing_sim_above_limit_refused` | `refuse` | `refuse` | `simulation_missing` | no |
| `SIM-06` | ethereum | `unknown_call_missing_sim_within_limit_warns_and_requires_ios` | `allow_with_warnings` | `allow_with_warnings` | `ok` | yes |
| `ARB-01` | ethereum | `personal_sign_utf8_allowed` | `allow` | `allow` | `ok` | no |
| `ARB-02` | ethereum | `personal_sign_raw_hash_refused` | `refuse` | `refuse` | `raw_hash_refused` | no |
| `ARB-03` | ethereum | `personal_sign_disguised_evm_tx_refused` | `refuse` | `refuse` | `disguised_transaction:evm_typed_tx` | no |
| `ARB-04` | tezos | `micheline_prefix_05_allowed` | `allow_with_warnings` | `allow_with_warnings` | `ok` | yes |
| `ARB-05` | tezos | `watermarked_op_03_refused` | `refuse` | `refuse` | `disguised_transaction:tezos_watermarked_op` | no |
| `ARB-06` | solana | `offchain_v0_message_allowed` | `allow` | `allow` | `ok` | no |
| `ARB-07` | solana | `disguised_solana_v0_tx_refused` | `refuse` | `refuse` | `disguised_transaction:solana_v0_tx` | no |
| `ARB-08` | tezos | `disguised_tezos_consensus_and_companion_key_ops_refused` | `refuse` | `refuse` | `disguised_transaction:tezos_unsigned_op` | no |
| `META-01` | ethereum | `name_resolution_mismatch_refused` | `refuse` | `refuse` | `name_resolution_mismatch` | no |
| `META-02` | ethereum | `token_decimals_provider_disagreement_refused` | `refuse` | `refuse` | `token_amount_refused:providers disagree` | no |
| `BIND-01` | ethereum | `approval_verification_rejects_selection_epoch_change_and_expiry_and_missing_ios` | `allow` | `allow` | `ok` | yes |
