import hashlib
import json
import struct
import unittest
from dataclasses import replace
from pathlib import Path

from experiments.signing_policy.policy import (
    DOMAIN_SEPARATOR,
    SPL_U64_MAX,
    UINT256_MAX,
    ZERO_EVM_ADDRESS,
    ActiveContext,
    IosConfirmation,
    NameResolutionRead,
    PolicyConfig,
    SigningRequest,
    SimulationObservation,
    TezosProtocolCapabilities,
    classify_request,
    evaluate_request,
    sign_ios_confirmation,
    verify_approval,
)
from experiments.token_amounts.policy import Asset, Read

ROOT = Path(__file__).resolve().parents[1]
INVENTORY_PATH = ROOT / "experiments/signing_policy/inventory.json"

NOW = 1_760_000_000
REVIEWED_AT = NOW
EXPIRES_AT = NOW + 90

EVM_ACCOUNT = "0x1111111111111111111111111111111111111111"
EVM_RECIPIENT = "0x2222222222222222222222222222222222222222"
EVM_CURATED_SPENDER = "0x3333333333333333333333333333333333333333"
EVM_UNKNOWN_SPENDER = "0x4444444444444444444444444444444444444444"
EVM_CURATED_DELEGATE = "0x5555555555555555555555555555555555555555"
EVM_UNKNOWN_DELEGATE = "0x6666666666666666666666666666666666666666"

SOL_ACCOUNT = "So11111111111111111111111111111111111111112"
SOL_RECIPIENT = "Vote111111111111111111111111111111111111111"
SOL_NONCE_ACCOUNT = "Nonce11111111111111111111111111111111111111"
SOL_FOREIGN_AUTH = "Stake11111111111111111111111111111111111111"
SOL_CURATED_SPENDER = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
SOL_UNKNOWN_SPENDER = "BadSpender111111111111111111111111111111111"

XTZ_TZ1_SOURCE = "tz1Mk7tsCHsJdcDMxR7StU7EWSmqSh8hdcEP"
XTZ_TZ4_SOURCE = "tz4F2fxv7s74393372583842758394827583"
XTZ_TZ5_SOURCE = "tz5c7vUDWabv2uRKQsmdfeng6xJcUBjDVEMX"
XTZ_TZ5_DEST = "tz5c7vUDWabv2uRKQsmdfeng6xJcUBjDVEMX"
XTZ_KT1_SPENDER = "KT1PWx2mnDueood7fEmfbBDKx1D9BAnnXitn"

BLOCK_HASH = b"\xb1" * 32
RESULT_HASH = b"\xc2" * 32
SESSION_ID = b"\x33" * 32
IOS_DEVICE_ID = "ios-enclave-device-1"
IOS_DEVICE_KEY = b"\x9e" * 32


def _evm_ctx(chain_id: str = "1", epoch: int = 8) -> ActiveContext:
    return ActiveContext(
        chain_family="evm",
        chain_id=chain_id,
        account=EVM_ACCOUNT,
        rendering_version=1,
        session_id=SESSION_ID,
        device_generation=3,
        selection_epoch=epoch,
    )


def _sol_ctx(epoch: int = 8) -> ActiveContext:
    return ActiveContext(
        chain_family="solana",
        chain_id="solana-mainnet",
        account=SOL_ACCOUNT,
        rendering_version=1,
        session_id=SESSION_ID,
        device_generation=3,
        selection_epoch=epoch,
    )


def _xtz_ctx(account: str = XTZ_TZ1_SOURCE, epoch: int = 8) -> ActiveContext:
    return ActiveContext(
        chain_family="tezos",
        chain_id="NetXdQprcVkpaWU",
        account=account,
        rendering_version=1,
        session_id=SESSION_ID,
        device_generation=3,
        selection_epoch=epoch,
    )


def _sims(
    ctx: ActiveContext,
    payload: bytes,
    *,
    status: str = "success",
    block_hash: bytes = BLOCK_HASH,
    result_hash: bytes = RESULT_HASH,
    simulated_at: int = NOW - 5,
    state_changed: bool = False,
) -> tuple[SimulationObservation, SimulationObservation]:
    p_hash = hashlib.sha3_256(payload).digest()
    one = SimulationObservation(
        provider="node-A",
        chain_id=ctx.chain_id,
        account=ctx.account,
        payload_hash=p_hash,
        block_hash=block_hash,
        block_number=21_000_000,
        result_hash=result_hash,
        status=status,  # type: ignore[arg-type]
        simulated_at=simulated_at,
        state_changed_after_simulation=state_changed,
    )
    two = replace(one, provider="node-B")
    return (one, two)


def _xtz_proto(
    ctx: ActiveContext,
    *,
    tz5_enable: bool = False,
    admitted: tuple[str, ...] = ("tz1",),
    block_hash: bytes = BLOCK_HASH,
) -> tuple[TezosProtocolCapabilities, TezosProtocolCapabilities]:
    one = TezosProtocolCapabilities(
        provider="octez-A",
        chain_id=ctx.chain_id,
        block_hash=block_hash,
        protocol_hash="PsUshuai1234567890",
        tz5_account_enable=tz5_enable,
        tz4_reveal_proof_required=True,
        admitted_source_prefixes=admitted,
    )
    two = replace(one, provider="octez-B")
    return (one, two)


def _default_config(**overrides) -> PolicyConfig:
    base = PolicyConfig(
        curated_spenders=frozenset(
            {
                ("1", EVM_CURATED_SPENDER.lower()),
                ("8453", EVM_CURATED_SPENDER.lower()),
                ("solana-mainnet", SOL_CURATED_SPENDER),
            }
        ),
        curated_eip7702_delegates=frozenset(
            {
                ("1", EVM_CURATED_DELEGATE.lower()),
                ("8453", EVM_CURATED_DELEGATE.lower()),
            }
        ),
        enrolled_ios_devices={IOS_DEVICE_ID: IOS_DEVICE_KEY},
        known_recipient_networks={
            EVM_RECIPIENT.lower(): frozenset({"1"}),
        },
    )
    return replace(base, **overrides)


class SigningPolicyConformanceTests(unittest.TestCase):
    def test_inventory_schema_and_case_uniqueness(self):
        inventory = json.loads(INVENTORY_PATH.read_text())
        self.assertEqual(inventory["policy_domain"], "kukai-signing-policy-v1")
        ids = [case["id"] for case in inventory["cases"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 45)
        chains = {case["chain"] for case in inventory["cases"]}
        self.assertEqual(chains, {"ethereum", "base", "solana", "tezos"})

    def test_policy_precedence_for_overlapping_requests(self):
        # PRECEDENCE-01: EIP-7702 authorization overrides transfer classification.
        ctx = _evm_ctx("1")
        payload = b"\x04\xf8\x10eip7702-with-value"
        req = SigningRequest(
            kind="native_transfer",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=payload,
            recipient=EVM_RECIPIENT,
            value_units=10,
            eip7702_authorizations=((1, EVM_CURATED_DELEGATE),),
            simulations=_sims(ctx, payload),
        )
        self.assertEqual(classify_request(req), "eip7702_authorization")
        dec = evaluate_request(req, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec.verdict, "allow")
        self.assertEqual(dec.category, "eip7702_authorization")
        self.assertTrue(dec.requires_ios)

        # PRECEDENCE-02: Disguised EIP-712 permit promotes to grant and refuses unlimited unknown spender.
        disguised = SigningRequest(
            kind="eip712_typed_message",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=b"eip712-disguised-permit",
            eip712_domain={"name": "Token", "version": "1", "chainId": 1, "verifyingContract": EVM_RECIPIENT},
            eip712_primary_type="OrderAuthorization",
            eip712_message={
                "owner": EVM_ACCOUNT,
                "spender": EVM_UNKNOWN_SPENDER,
                "value": UINT256_MAX,
                "nonce": 0,
                "deadline": NOW + 3600,
            },
        )
        self.assertEqual(classify_request(disguised), "grant")
        dec2 = evaluate_request(disguised, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec2.verdict, "refuse")
        self.assertEqual(dec2.reason, "unlimited_grant_unknown_spender")

    def test_eip712_typed_data_conformance_and_refusals(self):
        ctx = _evm_ctx("1")
        valid = SigningRequest(
            kind="eip712_typed_message",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=b"eip712-mail",
            eip712_domain={"name": "Mail", "version": "1", "chainId": 1, "verifyingContract": EVM_RECIPIENT},
            eip712_primary_type="Mail",
            eip712_message={"from": EVM_ACCOUNT, "contents": "Hello"},
        )
        # EIP712-01
        dec = evaluate_request(valid, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec.verdict, "allow")
        self.assertFalse(dec.requires_ios)
        self.assertEqual(dec.display["domain_chain_id"], 1)
        self.assertEqual(dec.display["message"], {"from": EVM_ACCOUNT, "contents": "Hello"})

        # EIP712-02: Base chainId while connected to Ethereum refuses.
        wrong_chain = replace(valid, eip712_domain={**valid.eip712_domain, "chainId": 8453})  # type: ignore[arg-type]
        dec_mismatch = evaluate_request(wrong_chain, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec_mismatch.verdict, "refuse")
        self.assertEqual(dec_mismatch.reason, "eip712_domain_chain_id_mismatch")

        # Bool / missing chainId refuses.
        bool_chain = replace(valid, eip712_domain={**valid.eip712_domain, "chainId": True})  # type: ignore[arg-type]
        self.assertEqual(
            evaluate_request(bool_chain, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT).reason,
            "eip712_invalid_domain_chain_id",
        )

        # EIP712-03: Malicious bidi override in domain or message refuses.
        bidi = replace(valid, eip712_domain={**valid.eip712_domain, "name": "Safe\u202eEvil"})  # type: ignore[arg-type]
        dec_bidi = evaluate_request(bidi, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec_bidi.verdict, "refuse")
        self.assertEqual(dec_bidi.reason, "malicious_metadata")

    def test_erc20_nft_approvals_and_permits(self):
        ctx = _evm_ctx("1")
        payload = b"\x02\xf8\x20erc20-approve"

        # GRANT-01: Bounded ERC-20 approve to curated spender requires iOS even with 0 immediate transfer value.
        bounded = SigningRequest(
            kind="erc20_approve",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=payload,
            spender=EVM_CURATED_SPENDER,
            grant_amount=500,
            value_units=0,
            simulations=_sims(ctx, payload),
        )
        dec1 = evaluate_request(bounded, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec1.verdict, "allow")
        self.assertTrue(dec1.requires_ios)
        self.assertEqual(dec1.display["grant_amount"], "500")

        # GRANT-02: Unlimited ERC-20 approve to unknown spender refuses by default.
        unlim = replace(bounded, spender=EVM_UNKNOWN_SPENDER, grant_amount=UINT256_MAX)
        dec2 = evaluate_request(unlim, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec2.verdict, "refuse")
        self.assertEqual(dec2.reason, "unlimited_grant_unknown_spender")

        # GRANT-03: Allowed with warnings + iOS when per-dApp opt-in is enabled.
        dec3 = evaluate_request(
            unlim,
            ctx,
            _default_config(allow_unlimited_unknown_spender_for_dapp=True),
            now=NOW,
            reviewed_at=REVIEWED_AT,
            expires_at=EXPIRES_AT,
        )
        self.assertEqual(dec3.verdict, "allow_with_warnings")
        self.assertTrue(dec3.requires_ios)
        self.assertIn("unlimited_grant", dec3.warnings)
        self.assertIn("unknown_spender", dec3.warnings)

        # GRANT-04: NFT setApprovalForAll(true) to unknown spender refuses.
        nft_grant = SigningRequest(
            kind="nft_approval",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=b"\x02\xf8\x20nft-approve-all",
            spender=EVM_UNKNOWN_SPENDER,
            grant_unlimited=True,
            simulations=_sims(ctx, b"\x02\xf8\x20nft-approve-all"),
        )
        dec4 = evaluate_request(nft_grant, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec4.verdict, "refuse")
        self.assertEqual(dec4.reason, "unlimited_grant_unknown_spender")

        # GRANT-05: NFT revocation allowed and still requires iOS confirmation.
        nft_revoke = replace(nft_grant, grant_unlimited=False, grant_revocation=True)
        dec5 = evaluate_request(nft_revoke, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec5.verdict, "allow")
        self.assertTrue(dec5.requires_ios)

        # GRANT-06 & GRANT-07: Base Permit2 batch unlimited unknown refused; bounded curated permit allowed with iOS.
        base_ctx = _evm_ctx("8453")
        permit2_batch = SigningRequest(
            kind="eip712_permit",
            chain_family="evm",
            chain_id="8453",
            account=EVM_ACCOUNT,
            payload_bytes=b"permit2-batch",
            eip712_domain={"name": "Permit2", "chainId": 8453, "verifyingContract": EVM_RECIPIENT},
            eip712_primary_type="PermitBatch",
            eip712_message={
                "spender": EVM_UNKNOWN_SPENDER,
                "details": [{"token": EVM_RECIPIENT, "amount": UINT256_MAX, "expiration": NOW + 3600}],
            },
        )
        dec6 = evaluate_request(permit2_batch, base_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec6.verdict, "refuse")
        self.assertEqual(dec6.reason, "unlimited_grant_unknown_spender")

        bounded_permit = SigningRequest(
            kind="eip712_permit",
            chain_family="evm",
            chain_id="8453",
            account=EVM_ACCOUNT,
            payload_bytes=b"permit-bounded",
            eip712_domain={"name": "USDC", "version": "2", "chainId": 8453, "verifyingContract": EVM_RECIPIENT},
            eip712_primary_type="Permit",
            eip712_message={
                "owner": EVM_ACCOUNT,
                "spender": EVM_CURATED_SPENDER,
                "value": 1_000_000,
                "nonce": 1,
                "deadline": NOW + 600,
            },
        )
        dec7 = evaluate_request(bounded_permit, base_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec7.verdict, "allow")
        self.assertTrue(dec7.requires_ios)
        self.assertEqual(dec7.display["grant_amount"], "1000000")
        self.assertEqual(dec7.display["grant_expiry"], NOW + 600)

        # Bounded PermitBatch includes batch amounts in the typed review.
        bounded_batch = replace(
            permit2_batch,
            eip712_message={
                "spender": EVM_CURATED_SPENDER,
                "details": [
                    {"token": EVM_RECIPIENT, "amount": 250, "expiration": NOW + 3600},
                    {"token": EVM_CURATED_SPENDER, "amount": 750, "expiration": NOW + 3600},
                ],
            },
        )
        dec_batch = evaluate_request(bounded_batch, base_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec_batch.verdict, "allow")
        self.assertEqual(dec_batch.display["grant_batch_amounts"], ["250", "750"])

    def test_eip7702_authorizations(self):
        eth_ctx = _evm_ctx("1")
        base_ctx = _evm_ctx("8453")
        payload = b"\x04\xf8\x20eip7702-auth"

        # EIP7702-01: Curated delegate allowed with iOS confirmation.
        req1 = SigningRequest(
            kind="eip7702_authorization",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=payload,
            eip7702_authorizations=((1, EVM_CURATED_DELEGATE),),
            simulations=_sims(eth_ctx, payload),
        )
        dec1 = evaluate_request(req1, eth_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec1.verdict, "allow")
        self.assertTrue(dec1.requires_ios)

        # EIP7702-02: Cross-chain chainId == 0 refused.
        req2 = replace(req1, eip7702_authorizations=((0, EVM_CURATED_DELEGATE),))
        dec2 = evaluate_request(req2, eth_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec2.verdict, "refuse")
        self.assertEqual(dec2.reason, "eip7702_cross_chain_refused")

        # EIP7702-03: Unknown delegate on Base refused.
        req3 = SigningRequest(
            kind="eip7702_authorization",
            chain_family="evm",
            chain_id="8453",
            account=EVM_ACCOUNT,
            payload_bytes=payload,
            eip7702_authorizations=((8453, EVM_UNKNOWN_DELEGATE),),
            simulations=_sims(base_ctx, payload),
        )
        dec3 = evaluate_request(req3, base_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec3.verdict, "refuse")
        self.assertEqual(dec3.reason, "eip7702_unknown_delegate")

        # EIP7702-04: Zero-address revocation warns and requires iOS.
        req4 = replace(req3, eip7702_authorizations=((8453, ZERO_EVM_ADDRESS),))
        dec4 = evaluate_request(req4, base_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec4.verdict, "allow_with_warnings")
        self.assertTrue(dec4.requires_ios)
        self.assertIn("eip7702_revocation", dec4.warnings)

    def test_evm_network_ambiguity(self):
        base_ctx = _evm_ctx("8453")
        payload = b"\x02\xf8\x20base-transfer"

        # EVM-AMBIGUITY-01: Recipient known only on Ethereum warns when sending on Base.
        req = SigningRequest(
            kind="native_transfer",
            chain_family="evm",
            chain_id="8453",
            account=EVM_ACCOUNT,
            payload_bytes=payload,
            recipient=EVM_RECIPIENT,
            value_units=10,
            simulations=_sims(base_ctx, payload),
        )
        dec = evaluate_request(req, base_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec.verdict, "allow_with_warnings")
        self.assertEqual(dec.display["network_name"], "Base")
        self.assertIn("recipient_known_only_on_other_network", dec.warnings)

        # EVM-AMBIGUITY-02: Chain mismatch refuses.
        eth_ctx = _evm_ctx("1")
        dec2 = evaluate_request(req, eth_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec2.verdict, "refuse")
        self.assertEqual(dec2.reason, "chain_id_mismatch")

    def test_solana_ordinary_durable_nonce_and_spl_approvals(self):
        ctx = _sol_ctx()
        payload = b"solana-tx-bytes"

        # SOL-01: Ordinary SOL transfer allowed.
        ordinary = SigningRequest(
            kind="native_transfer",
            chain_family="solana",
            chain_id="solana-mainnet",
            account=SOL_ACCOUNT,
            payload_bytes=payload,
            recipient=SOL_RECIPIENT,
            value_units=50,
            simulations=_sims(ctx, payload),
        )
        dec1 = evaluate_request(ordinary, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec1.verdict, "allow")
        self.assertFalse(dec1.requires_ios)

        # SOL-02: Durable-nonce with user's own account as authority warns "does not expire" + requires iOS.
        durable_ok = replace(
            ordinary,
            solana_durable_nonce=True,
            solana_nonce_account=SOL_NONCE_ACCOUNT,
            solana_nonce_authority=SOL_ACCOUNT,
        )
        dec2 = evaluate_request(durable_ok, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec2.verdict, "allow_with_warnings")
        self.assertTrue(dec2.requires_ios)
        self.assertIn("does_not_expire", dec2.warnings)
        self.assertEqual(dec2.display["expiry_behavior"], "does not expire")

        # SOL-03: Durable-nonce with foreign authority refuses.
        durable_bad = replace(durable_ok, solana_nonce_authority=SOL_FOREIGN_AUTH)
        dec3 = evaluate_request(durable_bad, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec3.verdict, "refuse")
        self.assertEqual(dec3.reason, "durable_nonce_foreign_authority")

        # SOL-04: Bounded SPL approve to curated spender allowed with iOS.
        spl_ok = SigningRequest(
            kind="spl_approve",
            chain_family="solana",
            chain_id="solana-mainnet",
            account=SOL_ACCOUNT,
            payload_bytes=b"spl-approve-bytes",
            spender=SOL_CURATED_SPENDER,
            grant_amount=1_000,
            simulations=_sims(ctx, b"spl-approve-bytes"),
        )
        dec4 = evaluate_request(spl_ok, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec4.verdict, "allow")
        self.assertTrue(dec4.requires_ios)

        # SOL-05: SPL u64::MAX approve to unknown spender refuses.
        spl_max = replace(spl_ok, spender=SOL_UNKNOWN_SPENDER, grant_amount=SPL_U64_MAX)
        dec5 = evaluate_request(spl_max, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec5.verdict, "refuse")
        self.assertEqual(dec5.reason, "unlimited_grant_unknown_spender")

        # SOL-06: SPL SetAuthority to unknown spender refuses.
        spl_auth = SigningRequest(
            kind="spl_set_authority",
            chain_family="solana",
            chain_id="solana-mainnet",
            account=SOL_ACCOUNT,
            payload_bytes=b"spl-set-auth",
            spender=SOL_UNKNOWN_SPENDER,
            simulations=_sims(ctx, b"spl-set-auth"),
        )
        dec6 = evaluate_request(spl_auth, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec6.verdict, "refuse")
        self.assertEqual(dec6.reason, "unlimited_grant_unknown_spender")

    def test_tezos_protocol_gating_and_original_bytes_binding(self):
        ctx = _xtz_ctx(XTZ_TZ1_SOURCE)
        payload = b"\x42" * 32 + b"\x6c" + b"\x17" * 53

        # XTZ-01: tz1 -> tz5 refused when tz5_account_enable is False.
        req_tz5 = SigningRequest(
            kind="native_transfer",
            chain_family="tezos",
            chain_id=ctx.chain_id,
            account=XTZ_TZ1_SOURCE,
            payload_bytes=payload,
            recipient=XTZ_TZ5_DEST,
            value_units=10,
            tezos_protocol_reads=_xtz_proto(ctx, tz5_enable=False),
            simulations=_sims(ctx, payload),
        )
        dec1 = evaluate_request(req_tz5, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec1.verdict, "refuse")
        self.assertEqual(dec1.reason, "tz5_disabled_by_protocol")

        # XTZ-02: tz1 -> tz5 allowed when tz5_account_enable is True.
        req_tz5_ok = replace(req_tz5, tezos_protocol_reads=_xtz_proto(ctx, tz5_enable=True))
        dec2 = evaluate_request(req_tz5_ok, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec2.verdict, "allow")

        # XTZ-03 & XTZ-04: tz4 reveal requires non-zero 96-byte proof of possession.
        tz4_ctx = _xtz_ctx(XTZ_TZ4_SOURCE)
        reveal_bytes = b"\x42" * 32 + b"\x6b" + b"\x22" * 60
        reveal_missing = SigningRequest(
            kind="tezos_reveal",
            chain_family="tezos",
            chain_id=tz4_ctx.chain_id,
            account=XTZ_TZ4_SOURCE,
            payload_bytes=reveal_bytes,
            tezos_operation_kind="reveal",
            tezos_tz4_proof=b"\x00" * 96,
            tezos_protocol_reads=_xtz_proto(tz4_ctx, admitted=("tz1", "tz4")),
            simulations=_sims(tz4_ctx, reveal_bytes),
        )
        dec3 = evaluate_request(reveal_missing, tz4_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec3.verdict, "refuse")
        self.assertEqual(dec3.reason, "missing_or_invalid_tz4_proof")

        reveal_ok = replace(reveal_missing, tezos_tz4_proof=b"\xab" * 96)
        dec4 = evaluate_request(reveal_ok, tz4_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec4.verdict, "allow")

        # XTZ-05: Unadmitted tz5 owned source refused (DEC-027).
        tz5_ctx = _xtz_ctx(XTZ_TZ5_SOURCE)
        tz5_src_req = SigningRequest(
            kind="native_transfer",
            chain_family="tezos",
            chain_id=tz5_ctx.chain_id,
            account=XTZ_TZ5_SOURCE,
            payload_bytes=payload,
            recipient=XTZ_TZ1_SOURCE,
            value_units=10,
            tezos_protocol_reads=_xtz_proto(tz5_ctx, tz5_enable=True, admitted=("tz1",)),
            simulations=_sims(tz5_ctx, payload),
        )
        dec5 = evaluate_request(tz5_src_req, tz5_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec5.verdict, "refuse")
        self.assertEqual(dec5.reason, "unadmitted_tezos_source_type")

        # XTZ-06: FA2 update_operators to unknown spender refused.
        fa2_req = SigningRequest(
            kind="fa2_update_operators",
            chain_family="tezos",
            chain_id=ctx.chain_id,
            account=XTZ_TZ1_SOURCE,
            payload_bytes=b"fa2-add-op",
            spender=XTZ_KT1_SPENDER,
            tezos_protocol_reads=_xtz_proto(ctx),
            simulations=_sims(ctx, b"fa2-add-op"),
        )
        dec6 = evaluate_request(fa2_req, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec6.verdict, "refuse")
        self.assertEqual(dec6.reason, "unlimited_grant_unknown_spender")

        # XTZ-07: Protocol capability provider disagreement refuses.
        p1, p2 = _xtz_proto(ctx, tz5_enable=True)
        disagree = replace(req_tz5_ok, tezos_protocol_reads=(p1, replace(p2, tz5_account_enable=False)))
        dec7 = evaluate_request(disagree, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec7.verdict, "refuse")
        self.assertEqual(dec7.reason, "provider_disagreement")

        # Protocol capability block hash mismatch with simulation refuses.
        stale_proto = replace(req_tz5_ok, tezos_protocol_reads=_xtz_proto(ctx, tz5_enable=True, block_hash=b"\x99" * 32))
        dec8 = evaluate_request(stale_proto, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec8.verdict, "refuse")
        self.assertEqual(dec8.reason, "tezos_protocol_simulation_block_mismatch")

        # Explicit default Unit parameter vs omitted canonical bytes produce distinct approval digests.
        explicit_unit_payload = payload + b"\xff\x00\x00\x00\x02\x03\x0b"
        req_unit = replace(
            req_tz5_ok,
            payload_bytes=explicit_unit_payload,
            simulations=_sims(ctx, explicit_unit_payload),
        )
        dec_unit = evaluate_request(req_unit, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        assert dec2.approval is not None and dec_unit.approval is not None
        self.assertNotEqual(dec2.approval.digest, dec_unit.approval.digest)

    def test_simulation_failures_staleness_disagreement_and_unknown_calls(self):
        ctx = _evm_ctx("1")
        payload = b"\x02\xf8\x20eth-transfer"
        base_req = SigningRequest(
            kind="native_transfer",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=payload,
            recipient=EVM_RECIPIENT,
            value_units=10,
            simulations=_sims(ctx, payload),
        )

        # SIM-01: Failed simulation refuses.
        dec1 = evaluate_request(
            replace(base_req, simulations=_sims(ctx, payload, status="failed")),
            ctx,
            _default_config(),
            now=NOW,
            reviewed_at=REVIEWED_AT,
            expires_at=EXPIRES_AT,
        )
        self.assertEqual(dec1.verdict, "refuse")
        self.assertEqual(dec1.reason, "simulation_failed")

        # SIM-02: Stale simulation (too old or in the future) refuses.
        for bad_ts in (NOW - 31, NOW + 1):
            dec2 = evaluate_request(
                replace(base_req, simulations=_sims(ctx, payload, simulated_at=bad_ts)),
                ctx,
                _default_config(),
                now=NOW,
                reviewed_at=REVIEWED_AT,
                expires_at=EXPIRES_AT,
            )
            self.assertEqual(dec2.verdict, "refuse")
            self.assertEqual(dec2.reason, "stale_simulation")

        # SIM-03: Provider disagreement refuses.
        s1, s2 = _sims(ctx, payload)
        for bad_second in (
            replace(s2, provider=s1.provider),
            replace(s2, result_hash=b"\xff" * 32),
            replace(s2, block_hash=b"\xee" * 32),
            replace(s2, status="failed"),
        ):
            dec3 = evaluate_request(
                replace(base_req, simulations=(s1, bad_second)),
                ctx,
                _default_config(),
                now=NOW,
                reviewed_at=REVIEWED_AT,
                expires_at=EXPIRES_AT,
            )
            self.assertEqual(dec3.verdict, "refuse")
            self.assertEqual(dec3.reason, "provider_disagreement")

        # SIM-04: State changed after simulation refuses.
        dec4 = evaluate_request(
            replace(base_req, simulations=_sims(ctx, payload, state_changed=True)),
            ctx,
            _default_config(),
            now=NOW,
            reviewed_at=REVIEWED_AT,
            expires_at=EXPIRES_AT,
        )
        self.assertEqual(dec4.verdict, "refuse")
        self.assertEqual(dec4.reason, "state_changed_after_simulation")

        # SIM-05 & SIM-06: Unknown contract call missing simulation refuses above limit (default 0),
        # warns and requires iOS when explicitly within a positive native-unit limit.
        call_req = SigningRequest(
            kind="unknown_contract_call",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=b"\x02\xf8\x20unknown-call",
            recipient=EVM_RECIPIENT,
            value_units=25,
            decoded_entrypoint="deposit()",
            simulations=None,
        )
        dec5 = evaluate_request(call_req, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec5.verdict, "refuse")
        self.assertEqual(dec5.reason, "simulation_missing")

        dec6 = evaluate_request(
            call_req,
            ctx,
            _default_config(no_simulation_native_limit_units=50),
            now=NOW,
            reviewed_at=REVIEWED_AT,
            expires_at=EXPIRES_AT,
        )
        self.assertEqual(dec6.verdict, "allow_with_warnings")
        self.assertTrue(dec6.requires_ios)
        self.assertIn("simulation_unavailable", dec6.warnings)

    def test_arbitrary_payload_conformance_and_disguised_tx_refusal(self):
        eth_ctx = _evm_ctx("1")
        xtz_ctx = _xtz_ctx()
        sol_ctx = _sol_ctx()

        # ARB-01: EVM personal_sign UTF-8 allowed (including >=60-byte messages with 'l' at byte 32).
        for msg in (
            b"Sign in to Kukai on 2026-12-20",
            b"Sign in to Kukai wallet portal: login request for account 0x111111111111",
        ):
            dec1 = evaluate_request(
                SigningRequest(
                    kind="arbitrary_payload",
                    chain_family="evm",
                    chain_id="1",
                    account=EVM_ACCOUNT,
                    payload_bytes=msg,
                    arbitrary_scheme="evm_personal_sign",
                ),
                eth_ctx,
                _default_config(),
                now=NOW,
                reviewed_at=REVIEWED_AT,
                expires_at=EXPIRES_AT,
            )
            self.assertEqual(dec1.verdict, "allow")

        # Raw unsigned Tezos manager operation (branch + tag 0x6c + curve tag 0x00) is still refused.
        dec_xtz_raw = evaluate_request(
            SigningRequest(
                kind="arbitrary_payload",
                chain_family="evm",
                chain_id="1",
                account=EVM_ACCOUNT,
                payload_bytes=b"\x42" * 32 + b"\x6c\x00" + b"\x17" * 52,
                arbitrary_scheme="evm_personal_sign",
            ),
            eth_ctx,
            _default_config(),
            now=NOW,
            reviewed_at=REVIEWED_AT,
            expires_at=EXPIRES_AT,
        )
        self.assertEqual(dec_xtz_raw.verdict, "refuse")
        self.assertEqual(dec_xtz_raw.reason, "disguised_transaction:tezos_unsigned_op")

        # ARB-02: Raw 32-byte binary or 64-hex hash refused.
        for raw_hash in (b"\xaa" * 32, b"0x" + b"ab" * 32):
            dec2 = evaluate_request(
                SigningRequest(
                    kind="arbitrary_payload",
                    chain_family="evm",
                    chain_id="1",
                    account=EVM_ACCOUNT,
                    payload_bytes=raw_hash,
                    arbitrary_scheme="evm_personal_sign",
                ),
                eth_ctx,
                _default_config(),
                now=NOW,
                reviewed_at=REVIEWED_AT,
                expires_at=EXPIRES_AT,
            )
            self.assertEqual(dec2.verdict, "refuse")
            self.assertEqual(dec2.reason, "raw_hash_refused")

        # ARB-03: Disguised EVM EIP-1559 tx refused.
        dec3 = evaluate_request(
            SigningRequest(
                kind="arbitrary_payload",
                chain_family="evm",
                chain_id="1",
                account=EVM_ACCOUNT,
                payload_bytes=b"\x02\xf8\x40" + b"\x01" * 64,
                arbitrary_scheme="evm_personal_sign",
            ),
            eth_ctx,
            _default_config(),
            now=NOW,
            reviewed_at=REVIEWED_AT,
            expires_at=EXPIRES_AT,
        )
        self.assertEqual(dec3.verdict, "refuse")
        self.assertEqual(dec3.reason, "disguised_transaction:evm_typed_tx")

        # ARB-04 & ARB-05: Tezos 0x05 Micheline allowed; 0x03 watermarked operation refused.
        dec4 = evaluate_request(
            SigningRequest(
                kind="arbitrary_payload",
                chain_family="tezos",
                chain_id=xtz_ctx.chain_id,
                account=XTZ_TZ1_SOURCE,
                payload_bytes=b"\x05\x01\x00\x00\x00\x05hello",
                arbitrary_scheme="tezos_micheline",
            ),
            xtz_ctx,
            _default_config(),
            now=NOW,
            reviewed_at=REVIEWED_AT,
            expires_at=EXPIRES_AT,
        )
        self.assertEqual(dec4.verdict, "allow")

        dec5 = evaluate_request(
            SigningRequest(
                kind="arbitrary_payload",
                chain_family="tezos",
                chain_id=xtz_ctx.chain_id,
                account=XTZ_TZ1_SOURCE,
                payload_bytes=b"\x03" + b"\x42" * 40,
                arbitrary_scheme="tezos_micheline",
            ),
            xtz_ctx,
            _default_config(),
            now=NOW,
            reviewed_at=REVIEWED_AT,
            expires_at=EXPIRES_AT,
        )
        self.assertEqual(dec5.verdict, "refuse")
        self.assertEqual(dec5.reason, "disguised_transaction:tezos_watermarked_op")

        # Truncated or trailing Tezos Micheline packed data is refused.
        for bad_micheline in (
            b"\x05\x01\x00\x00\x00\x10hi",
            b"\x05\x01\x00\x00\x00\x05helloEXTRA",
            b"\x05\x00\x80",
        ):
            dec_bad_xtz = evaluate_request(
                SigningRequest(
                    kind="arbitrary_payload",
                    chain_family="tezos",
                    chain_id=xtz_ctx.chain_id,
                    account=XTZ_TZ1_SOURCE,
                    payload_bytes=bad_micheline,
                    arbitrary_scheme="tezos_micheline",
                ),
                xtz_ctx,
                _default_config(),
                now=NOW,
                reviewed_at=REVIEWED_AT,
                expires_at=EXPIRES_AT,
            )
            self.assertEqual(dec_bad_xtz.verdict, "refuse")
            self.assertEqual(dec_bad_xtz.reason, "tezos_malformed_micheline_payload")

        # ARB-06 & ARB-07: Solana off-chain v0 allowed; truncated/malformed off-chain and disguised v0 tx refused.
        dec6 = evaluate_request(
            SigningRequest(
                kind="arbitrary_payload",
                chain_family="solana",
                chain_id="solana-mainnet",
                account=SOL_ACCOUNT,
                payload_bytes=b"\xffsolana offchain\x00\x00\x05\x00hello",
                arbitrary_scheme="solana_sign_message",
            ),
            sol_ctx,
            _default_config(),
            now=NOW,
            reviewed_at=REVIEWED_AT,
            expires_at=EXPIRES_AT,
        )
        self.assertEqual(dec6.verdict, "allow")
        self.assertEqual(dec6.display["text"], "hello")

        for bad_offchain in (
            b"\xffsolana offchain\x00\x00\x0a\x00hello",
            b"\xffsolana offchain\x00\x00\x05\x00helloEXTRA",
            b"\xffsolana offchain\x00\x00hello",
        ):
            dec_bad_sol = evaluate_request(
                SigningRequest(
                    kind="arbitrary_payload",
                    chain_family="solana",
                    chain_id="solana-mainnet",
                    account=SOL_ACCOUNT,
                    payload_bytes=bad_offchain,
                    arbitrary_scheme="solana_sign_message",
                ),
                sol_ctx,
                _default_config(),
                now=NOW,
                reviewed_at=REVIEWED_AT,
                expires_at=EXPIRES_AT,
            )
            self.assertEqual(dec_bad_sol.verdict, "refuse")
            self.assertEqual(dec_bad_sol.reason, "malformed_solana_offchain_message")

        dec7 = evaluate_request(
            SigningRequest(
                kind="arbitrary_payload",
                chain_family="solana",
                chain_id="solana-mainnet",
                account=SOL_ACCOUNT,
                payload_bytes=b"\x80\x01\x00\x01\x02" + b"\x11" * 96,
                arbitrary_scheme="solana_sign_message",
            ),
            sol_ctx,
            _default_config(),
            now=NOW,
            reviewed_at=REVIEWED_AT,
            expires_at=EXPIRES_AT,
        )
        self.assertEqual(dec7.verdict, "refuse")
        self.assertEqual(dec7.reason, "disguised_transaction:solana_v0_tx")

    def test_malicious_metadata_and_token_decimals_integration(self):
        ctx = _evm_ctx("1")
        payload = b"\x02\xf8\x20erc20-transfer"
        asset = Asset("1", EVM_CURATED_SPENDER, "0", "ERC-20")

        # META-01: Name resolution mismatch refuses.
        req_name = SigningRequest(
            kind="native_transfer",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=payload,
            recipient=EVM_RECIPIENT,
            value_units=10,
            name_resolution_reads=(
                NameResolutionRead("ens-A", "alice.eth", EVM_UNKNOWN_SPENDER, "1"),
                NameResolutionRead("ens-B", "alice.eth", EVM_UNKNOWN_SPENDER, "1"),
            ),
            simulations=_sims(ctx, payload),
        )
        dec1 = evaluate_request(req_name, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec1.verdict, "refuse")
        self.assertEqual(dec1.reason, "name_resolution_mismatch")

        # META-02: Token transfer with disagreeing decimals refuses via token_amounts.policy.
        r1 = Read("node-A", asset, "block-1", "onchain", 6)
        r2 = Read("node-B", asset, "block-1", "onchain", 18)
        req_tok = SigningRequest(
            kind="token_transfer",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=payload,
            recipient=EVM_RECIPIENT,
            value_units=100,
            asset=asset,
            token_block="block-1",
            token_reads=(r1, r2),
            simulations=_sims(ctx, payload),
        )
        dec2 = evaluate_request(req_tok, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec2.verdict, "refuse")
        self.assertEqual(dec2.reason, "token_amount_refused:providers disagree")

    def test_canonical_approval_binding_verification_and_ios_confirmation(self):
        # BIND-01
        ctx = _evm_ctx("1", epoch=8)
        payload = b"\x02\xf8\x20erc20-approve-bound"
        req = SigningRequest(
            kind="erc20_approve",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=payload,
            spender=EVM_CURATED_SPENDER,
            grant_amount=500,
            simulations=_sims(ctx, payload),
        )
        cfg = _default_config()
        dec = evaluate_request(req, ctx, cfg, now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec.verdict, "allow")
        assert dec.approval is not None
        approval = dec.approval

        # Independently reproduce canonical digest.
        def lp(b: bytes) -> bytes:
            return struct.pack(">I", len(b)) + b

        expected_digest = hashlib.sha3_256(
            b"".join(
                (
                    DOMAIN_SEPARATOR,
                    lp(b"grant"),
                    lp(b"evm"),
                    lp(b"1"),
                    lp(EVM_ACCOUNT.encode("utf-8")),
                    lp(payload),
                    BLOCK_HASH,
                    RESULT_HASH,
                    struct.pack(">I", ctx.rendering_version),
                    SESSION_ID,
                    struct.pack(">QQQQB", ctx.device_generation, ctx.selection_epoch, REVIEWED_AT, EXPIRES_AT, 1),
                )
            )
        ).digest()
        self.assertEqual(approval.digest, expected_digest)

        # Missing, unenrolled, wrong-generation, wrong-digest, or forged iOS confirmation refuses.
        self.assertEqual(verify_approval(approval, req, ctx, cfg, now=NOW), (False, "ios_confirmation_required"))
        valid_ios = sign_ios_confirmation(
            device_id=IOS_DEVICE_ID,
            device_key=IOS_DEVICE_KEY,
            device_generation=ctx.device_generation,
            approval_digest=approval.digest,
        )
        self.assertEqual(
            verify_approval(
                approval,
                req,
                ctx,
                cfg,
                now=NOW,
                ios_confirmation=replace(valid_ios, device_id="unknown-ios-device"),
            ),
            (False, "ios_device_not_enrolled"),
        )
        self.assertEqual(
            verify_approval(
                approval,
                req,
                ctx,
                cfg,
                now=NOW,
                ios_confirmation=replace(valid_ios, device_generation=ctx.device_generation - 1),
            ),
            (False, "ios_device_generation_mismatch"),
        )
        self.assertEqual(
            verify_approval(
                approval,
                req,
                ctx,
                cfg,
                now=NOW,
                ios_confirmation=replace(valid_ios, approval_digest=b"\x00" * 32),
            ),
            (False, "ios_confirmation_digest_mismatch"),
        )
        self.assertEqual(
            verify_approval(
                approval,
                req,
                ctx,
                cfg,
                now=NOW,
                ios_confirmation=IosConfirmation(
                    device_id=IOS_DEVICE_ID,
                    device_generation=ctx.device_generation,
                    approval_digest=approval.digest,
                    authenticator=b"\x00" * 32,
                ),
            ),
            (False, "ios_confirmation_invalid_authenticator"),
        )

        # Valid enrolled iOS confirmation succeeds within half-open interval [reviewed_at, expires_at).
        self.assertEqual(
            verify_approval(approval, req, ctx, cfg, now=REVIEWED_AT, ios_confirmation=valid_ios),
            (True, "ok"),
        )
        self.assertEqual(
            verify_approval(
                approval,
                replace(req, simulations=_sims(ctx, payload, simulated_at=EXPIRES_AT - 5)),
                ctx,
                cfg,
                now=EXPIRES_AT - 1,
                ios_confirmation=valid_ios,
            ),
            (True, "ok"),
        )

        # Expiry boundaries.
        self.assertEqual(
            verify_approval(approval, req, ctx, cfg, now=EXPIRES_AT, ios_confirmation=valid_ios),
            (False, "approval_expired"),
        )
        self.assertEqual(
            verify_approval(approval, req, ctx, cfg, now=REVIEWED_AT - 1, ios_confirmation=valid_ios),
            (False, "approval_not_yet_valid"),
        )

        # Selection epoch change (switching away and back) rejects.
        self.assertEqual(
            verify_approval(
                approval, req, replace(ctx, selection_epoch=9), cfg, now=NOW, ios_confirmation=valid_ios
            ),
            (False, "approval_binding_mismatch"),
        )

        # Post-simulation block/result change rejects.
        changed_sim_req = replace(req, simulations=_sims(ctx, payload, result_hash=b"\xdd" * 32))
        self.assertEqual(
            verify_approval(approval, changed_sim_req, ctx, cfg, now=NOW, ios_confirmation=valid_ios),
            (False, "approval_binding_mismatch"),
        )

        # Rendering version, session ID, or device generation change rejects.
        for ctx_delta in (
            {"rendering_version": 2},
            {"session_id": b"\x44" * 32},
            {"device_generation": 4},
        ):
            self.assertEqual(
                verify_approval(
                    approval, req, replace(ctx, **ctx_delta), cfg, now=NOW, ios_confirmation=valid_ios
                ),
                (False, "approval_binding_mismatch"),
            )


if __name__ == "__main__":
    unittest.main()
