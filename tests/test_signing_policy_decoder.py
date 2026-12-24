"""Unit tests for canonical caller byte-decoding verification and signing-approval trace conformance."""

from __future__ import annotations

import dataclasses
import hashlib
import importlib.util
import json
import struct
import sys
import unittest
from pathlib import Path

from experiments.signing_policy.decoder import (
    SOLANA_SPL_TOKEN_2022_PROGRAM,
    SOLANA_SPL_TOKEN_PROGRAM,
    SOLANA_SYSTEM_PROGRAM,
    DecodeError,
    b58encode,
    build_request_from_bytes,
    decode_evm_unsigned_tx,
    decode_solana_message,
    decode_tezos_unsigned_op,
    encode_eip712_canonical_payload,
    encode_erc20_approve_calldata,
    encode_erc20_transfer_calldata,
    encode_evm_eip1559_tx,
    encode_evm_eip7702_tx,
    encode_set_approval_for_all_calldata,
    encode_solana_v0_message,
    evaluate_decoded_request,
    verify_decoded_approval,
    verify_request_matches_bytes,
)
from experiments.signing_policy.policy import (
    EVM_UNLIMITED_THRESHOLD,
    SPL_U64_MAX,
    UINT256_MAX,
    ActiveContext,
    PolicyConfig,
    SigningRequest,
    SimulationObservation,
    TezosProtocolCapabilities,
    sign_ios_confirmation,
)
from experiments.token_amounts.policy import Asset, Read

ROOT = Path(__file__).resolve().parents[1]
ALLOY_VECTOR_PATH = ROOT / "experiments/secp256k1-signing/tests/approval/vector.json"
TEZOS_SYNTHETIC_PATH = ROOT / "experiments/tezos-encoding/synthetic.json"
SIGNING_MODEL_CHECK = ROOT / "experiments/signing-approval-model/check.py"


def _sim_pair(
    *,
    chain_id: str,
    account: str,
    payload: bytes,
    block_hash: bytes = b"\xb1" * 32,
    result_hash: bytes = b"\xc2" * 32,
    simulated_at: int = 1_700_000_000,
) -> tuple[SimulationObservation, SimulationObservation]:
    ph = hashlib.sha3_256(payload).digest()
    return (
        SimulationObservation(
            provider="primary",
            chain_id=chain_id,
            account=account,
            payload_hash=ph,
            block_hash=block_hash,
            block_number=42,
            result_hash=result_hash,
            status="success",
            simulated_at=simulated_at,
        ),
        SimulationObservation(
            provider="secondary",
            chain_id=chain_id,
            account=account,
            payload_hash=ph,
            block_hash=block_hash,
            block_number=42,
            result_hash=result_hash,
            status="success",
            simulated_at=simulated_at,
        ),
    )


def _b58decode_32(addr: str) -> bytes:
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    num = 0
    for ch in addr:
        num = num * 58 + alphabet.index(ch)
    leading = len(addr) - len(addr.lstrip("1"))
    raw = num.to_bytes((num.bit_length() + 7) // 8, "big") if num else b""
    out = b"\x00" * leading + raw
    assert len(out) == 32
    return out


class SigningPolicyDecoderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.account = "0x1111111111111111111111111111111111111111"
        self.recipient = "0x2222222222222222222222222222222222222222"
        self.spender = "0x3333333333333333333333333333333333333333"
        self.unknown_spender = "0x4444444444444444444444444444444444444444"
        self.token_a = "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        self.token_b = "0xbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
        self.delegate = "0x5555555555555555555555555555555555555555"
        self.session_id = b"\x33" * 32
        self.ios_key = b"\x77" * 32
        self.now = 1_700_000_000
        self.config = PolicyConfig(
            curated_spenders=frozenset({("1", self.spender), ("8453", self.spender)}),
            curated_eip7702_delegates=frozenset({("1", self.delegate)}),
            enrolled_ios_devices={"ios-1": self.ios_key},
            web_native_limit_units=10_000,
        )

    def test_real_alloy_base_eip1559_vector_decodes_and_binds(self) -> None:
        vec = json.loads(ALLOY_VECTOR_PATH.read_text())
        payload = bytes.fromhex(vec["unsigned_transaction"])
        decoded = decode_evm_unsigned_tx(payload)
        self.assertEqual(decoded.kind, "native_transfer")
        self.assertEqual(decoded.chain_id, str(vec["chain_id"]))
        self.assertEqual(decoded.recipient, "0x" + vec["recipient"])
        self.assertEqual(decoded.value_units, int(vec["value_wei"]))

        account = "0x" + vec["account"]
        ctx = ActiveContext(
            chain_family="evm",
            chain_id=str(vec["chain_id"]),
            account=account,
            rendering_version=vec["rendering_version"],
            session_id=bytes.fromhex(vec["session_id"]),
            device_generation=vec["device_generation"],
            selection_epoch=vec["selection_epoch"],
        )
        req = build_request_from_bytes(
            chain_family="evm",
            chain_id=str(vec["chain_id"]),
            account=account,
            payload_bytes=payload,
            simulations=_sim_pair(
                chain_id=str(vec["chain_id"]),
                account=account,
                payload=payload,
                block_hash=bytes.fromhex(vec["simulation_block_hash"]),
                result_hash=bytes.fromhex(vec["simulation_result_hash"]),
                simulated_at=vec["reviewed_at"],
            ),
        )
        dec = evaluate_decoded_request(
            req,
            ctx,
            self.config,
            now=vec["reviewed_at"],
            reviewed_at=vec["reviewed_at"],
            expires_at=vec["expires_at"],
        )
        self.assertEqual(dec.verdict, "allow")
        self.assertTrue(dec.requires_ios)
        assert dec.approval is not None
        ios_sig = sign_ios_confirmation(
            device_id="ios-1",
            device_key=self.ios_key,
            device_generation=vec["device_generation"],
            approval_digest=dec.approval.digest,
        )
        ok, reason = verify_decoded_approval(
            dec.approval,
            req,
            ctx,
            self.config,
            now=vec["reviewed_at"] + 5,
            ios_confirmation=ios_sig,
        )
        self.assertTrue(ok, reason)

    def test_approve_max_bytes_mislabeled_as_small_native_transfer_is_refused(self) -> None:
        """PR #93 review attack: approve(0x4444..., MAX) bytes labelled as native transfer of 10."""
        approve_tx = encode_evm_eip1559_tx(
            chain_id=1,
            nonce=1,
            max_priority_fee=1,
            max_fee=10,
            gas_limit=60_000,
            to=self.token_a,
            value=0,
            data=encode_erc20_approve_calldata(self.unknown_spender, UINT256_MAX),
        )
        ctx = ActiveContext("evm", "1", self.account, 1, self.session_id, 1, 1)
        mislabeled = SigningRequest(
            kind="native_transfer",
            chain_family="evm",
            chain_id="1",
            account=self.account,
            payload_bytes=approve_tx,
            recipient=self.recipient,
            value_units=10,
            simulations=_sim_pair(chain_id="1", account=self.account, payload=approve_tx, simulated_at=self.now),
        )
        dec = evaluate_decoded_request(
            mislabeled,
            ctx,
            self.config,
            now=self.now,
            reviewed_at=self.now,
            expires_at=self.now + 60,
        )
        self.assertEqual(dec.verdict, "refuse")
        self.assertIn("payload_field_mismatch:kind", dec.reason)

        # When derived directly from bytes, the policy engine sees the unlimited unknown-spender grant and refuses it.
        derived = build_request_from_bytes(
            chain_family="evm",
            chain_id="1",
            account=self.account,
            payload_bytes=approve_tx,
            simulations=_sim_pair(chain_id="1", account=self.account, payload=approve_tx, simulated_at=self.now),
        )
        dec_derived = evaluate_decoded_request(
            derived,
            ctx,
            self.config,
            now=self.now,
            reviewed_at=self.now,
            expires_at=self.now + 60,
        )
        self.assertEqual(dec_derived.verdict, "refuse")
        self.assertEqual(dec_derived.reason, "unlimited_grant_unknown_spender")

    def test_evm_token_contract_spoofing_and_calldata_variants(self) -> None:
        # ERC-20 transfer to token_a, but caller declares Asset(contract=token_b).
        tx = encode_evm_eip1559_tx(
            chain_id=1,
            nonce=2,
            max_priority_fee=1,
            max_fee=10,
            gas_limit=60_000,
            to=self.token_a,
            value=0,
            data=encode_erc20_transfer_calldata(self.recipient, 500),
        )
        asset_b = Asset(chain="1", contract=self.token_b, token_id="0", standard="ERC-20")
        req = build_request_from_bytes(
            chain_family="evm",
            chain_id="1",
            account=self.account,
            payload_bytes=tx,
            asset=asset_b,
            token_reads=(
                Read("p1", asset_b, "b1", "onchain", 6),
                Read("p2", asset_b, "b1", "onchain", 6),
            ),
            token_block="b1",
        )
        ok, reason, _ = verify_request_matches_bytes(req)
        self.assertFalse(ok)
        self.assertEqual(reason, "payload_field_mismatch:asset_contract")

        # NFT setApprovalForAll(operator, true/false) and non-canonical bool=2 refused.
        nft_tx = encode_evm_eip1559_tx(
            chain_id=1,
            nonce=3,
            max_priority_fee=1,
            max_fee=10,
            gas_limit=60_000,
            to=self.token_a,
            value=0,
            data=encode_set_approval_for_all_calldata(self.spender, True),
        )
        d_nft = decode_evm_unsigned_tx(nft_tx)
        self.assertEqual(d_nft.kind, "nft_approval")
        self.assertEqual(d_nft.spender, self.spender)
        self.assertTrue(d_nft.grant_unlimited)
        self.assertFalse(d_nft.grant_revocation)

        bad_bool_data = bytes.fromhex("a22cb465") + b"\x00" * 12 + bytes.fromhex(self.spender[2:]) + (2).to_bytes(32, "big")
        bad_nft = encode_evm_eip1559_tx(
            chain_id=1,
            nonce=3,
            max_priority_fee=1,
            max_fee=10,
            gas_limit=60_000,
            to=self.token_a,
            value=0,
            data=bad_bool_data,
        )
        with self.assertRaises(DecodeError) as exc_ctx:
            decode_evm_unsigned_tx(bad_nft)
        self.assertEqual(exc_ctx.exception.code, "evm_abi_noncanonical_bool")

    def test_evm_eip7702_curated_and_combined_approve_refusal(self) -> None:
        ctx = ActiveContext("evm", "1", self.account, 1, self.session_id, 1, 1)
        # Curated EIP-7702 authorization with empty calldata -> allowed with iOS.
        tx_7702 = encode_evm_eip7702_tx(
            chain_id=1,
            nonce=1,
            max_priority_fee=1,
            max_fee=10,
            gas_limit=50_000,
            to=self.account,
            value=0,
            authorizations=[(1, self.delegate, 0)],
        )
        req_7702 = build_request_from_bytes(
            chain_family="evm",
            chain_id="1",
            account=self.account,
            payload_bytes=tx_7702,
            simulations=_sim_pair(chain_id="1", account=self.account, payload=tx_7702, simulated_at=self.now),
        )
        dec = evaluate_decoded_request(
            req_7702, ctx, self.config, now=self.now, reviewed_at=self.now, expires_at=self.now + 60
        )
        self.assertEqual(dec.verdict, "allow")
        self.assertTrue(dec.requires_ios)

        # Truncated 3-field EIP-7702 authorization tuples (missing y_parity, r, s) must be refused.
        from experiments.signing_policy.decoder import rlp_encode, rlp_int_bytes

        bad_7702 = b"\x04" + rlp_encode(
            [
                rlp_int_bytes(1),
                rlp_int_bytes(0),
                rlp_int_bytes(1),
                rlp_int_bytes(2),
                rlp_int_bytes(100_000),
                bytes.fromhex(self.account[2:]),
                rlp_int_bytes(0),
                b"",
                [],
                [[rlp_int_bytes(1), bytes.fromhex(self.delegate[2:]), rlp_int_bytes(0)]],
            ]
        )
        with self.assertRaises(DecodeError) as cm_7702:
            decode_evm_unsigned_tx(bad_7702)
        self.assertEqual(cm_7702.exception.code, "evm_7702_invalid_authorization_tuple")

        # Combined EIP-7702 + ERC-20 approve calldata -> refused by policy.
        tx_combined = encode_evm_eip7702_tx(
            chain_id=1,
            nonce=2,
            max_priority_fee=1,
            max_fee=10,
            gas_limit=80_000,
            to=self.token_a,
            value=0,
            authorizations=[(1, self.delegate, 0)],
            data=encode_erc20_approve_calldata(self.unknown_spender, EVM_UNLIMITED_THRESHOLD),
        )
        req_combined = build_request_from_bytes(
            chain_family="evm",
            chain_id="1",
            account=self.account,
            payload_bytes=tx_combined,
            simulations=_sim_pair(chain_id="1", account=self.account, payload=tx_combined, simulated_at=self.now),
        )
        dec_comb = evaluate_decoded_request(
            req_combined, ctx, self.config, now=self.now, reviewed_at=self.now, expires_at=self.now + 60
        )
        self.assertEqual(dec_comb.verdict, "refuse")
        self.assertEqual(dec_comb.reason, "eip7702_combined_request_unsupported")

    def test_evm_noncanonical_rlp_and_trailing_bytes_refused(self) -> None:
        valid = encode_evm_eip1559_tx(
            chain_id=1,
            nonce=1,
            max_priority_fee=1,
            max_fee=10,
            gas_limit=21_000,
            to=self.recipient,
            value=10,
        )
        with self.assertRaises(DecodeError) as exc_ctx:
            decode_evm_unsigned_tx(valid + b"\x00")
        self.assertEqual(exc_ctx.exception.code, "evm_tx_trailing_bytes")

        # Non-zero upper 12 bytes in ABI address word refused.
        bad_addr_data = bytes.fromhex("095ea7b3") + b"\x01" + b"\x00" * 11 + bytes.fromhex(self.spender[2:]) + (10).to_bytes(32, "big")
        bad_tx = encode_evm_eip1559_tx(
            chain_id=1,
            nonce=1,
            max_priority_fee=1,
            max_fee=10,
            gas_limit=60_000,
            to=self.token_a,
            value=0,
            data=bad_addr_data,
        )
        with self.assertRaises(DecodeError) as exc_ctx2:
            decode_evm_unsigned_tx(bad_tx)
        self.assertEqual(exc_ctx2.exception.code, "evm_abi_noncanonical_address_padding")

    def test_real_octez_tezos_synthetic_vectors_and_amount_mismatch_refusal(self) -> None:
        syn = json.loads(TEZOS_SYNTHETIC_PATH.read_text())
        source = syn["transaction"]["source"]
        tz5_entry = syn["destinations"]["tz5"]
        payload = bytes.fromhex(tz5_entry["expected"])

        decoded = decode_tezos_unsigned_op(payload)
        self.assertEqual(decoded.kind, "native_transfer")
        self.assertEqual(decoded.source, source)
        self.assertEqual(decoded.recipient, tz5_entry["destination"])
        self.assertEqual(decoded.value_units, 1_000_000)

        # Reproduce PR #93's XTZ-02 mismatch: bytes encode 1_000_000 but caller claims value_units=10.
        ctx = ActiveContext("tezos", "NetXdQprcVkpaWU", source, 1, self.session_id, 1, 1)
        proto_reads = (
            TezosProtocolCapabilities("p1", "NetXdQprcVkpaWU", b"\xb1" * 32, "PsUshuai", tz5_account_enable=True),
            TezosProtocolCapabilities("p2", "NetXdQprcVkpaWU", b"\xb1" * 32, "PsUshuai", tz5_account_enable=True),
        )
        mismatched = SigningRequest(
            kind="native_transfer",
            chain_family="tezos",
            chain_id="NetXdQprcVkpaWU",
            account=source,
            payload_bytes=payload,
            recipient=tz5_entry["destination"],
            value_units=10,
            tezos_protocol_reads=proto_reads,
            simulations=_sim_pair(chain_id="NetXdQprcVkpaWU", account=source, payload=payload, simulated_at=self.now),
        )
        dec_bad = evaluate_decoded_request(
            mismatched, ctx, self.config, now=self.now, reviewed_at=self.now, expires_at=self.now + 60
        )
        self.assertEqual(dec_bad.verdict, "refuse")
        self.assertEqual(dec_bad.reason, "payload_field_mismatch:value_units")

        # Derived directly from bytes: allowed and requires iOS (1_000_000 > web_native_limit_units=10_000).
        derived = build_request_from_bytes(
            chain_family="tezos",
            chain_id="NetXdQprcVkpaWU",
            account=source,
            payload_bytes=payload,
            tezos_protocol_reads=proto_reads,
            simulations=_sim_pair(chain_id="NetXdQprcVkpaWU", account=source, payload=payload, simulated_at=self.now),
        )
        dec_ok = evaluate_decoded_request(
            derived, ctx, self.config, now=self.now, reviewed_at=self.now, expires_at=self.now + 60
        )
        self.assertEqual(dec_ok.verdict, "allow")
        self.assertTrue(dec_ok.requires_ios)

        # Trailing byte on Tezos unsigned op refused.
        with self.assertRaises(DecodeError) as exc_ctx:
            decode_tezos_unsigned_op(payload + b"\x00")
        self.assertEqual(exc_ctx.exception.code, "tezos_op_trailing_bytes")

    def test_solana_v0_transfer_durable_nonce_and_spl_approve_decoding(self) -> None:
        payer_pk = b"\x11" * 32
        dest_pk = b"\x22" * 32
        nonce_pk = b"\x33" * 32
        delegate_pk = b"\x44" * 32
        sys_pk = _b58decode_32(SOLANA_SYSTEM_PROGRAM)
        spl_pk = _b58decode_32(SOLANA_SPL_TOKEN_PROGRAM)
        blockhash = b"\x99" * 32

        # 1. Durable nonce + System Transfer (self authority).
        msg_durable = encode_solana_v0_message(
            account_keys=[payer_pk, dest_pk, nonce_pk, sys_pk],
            num_required_signatures=1,
            num_readonly_signed=0,
            num_readonly_unsigned=1,
            recent_blockhash=blockhash,
            instructions=[
                (3, [2, 2, 0], struct.pack("<I", 4)),  # AdvanceNonceAccount(nonce, recentBlockhashes, authority=payer)
                (3, [0, 1], struct.pack("<IQ", 2, 500)),  # System Transfer 500 lamports
            ],
        )
        d_sol = decode_solana_message(msg_durable)
        self.assertEqual(d_sol.kind, "native_transfer")
        self.assertEqual(d_sol.source, b58encode(payer_pk))
        self.assertEqual(d_sol.recipient, b58encode(dest_pk))
        self.assertEqual(d_sol.value_units, 500)
        self.assertTrue(d_sol.solana_durable_nonce)
        self.assertEqual(d_sol.solana_nonce_authority, b58encode(payer_pk))

        # Policy engine sees durable nonce -> warns "does not expire" and requires iOS.
        ctx_sol = ActiveContext("solana", "mainnet-beta", b58encode(payer_pk), 1, self.session_id, 1, 1)
        req_sol = build_request_from_bytes(
            chain_family="solana",
            chain_id="mainnet-beta",
            account=b58encode(payer_pk),
            payload_bytes=msg_durable,
            simulations=_sim_pair(
                chain_id="mainnet-beta", account=b58encode(payer_pk), payload=msg_durable, simulated_at=self.now
            ),
        )
        dec_sol = evaluate_decoded_request(
            req_sol, ctx_sol, self.config, now=self.now, reviewed_at=self.now, expires_at=self.now + 60
        )
        self.assertEqual(dec_sol.verdict, "allow_with_warnings")
        self.assertTrue(dec_sol.requires_ios)
        self.assertIn("does_not_expire", dec_sol.warnings)

        # 2. SPL Approve with exact u64::MAX to unknown delegate -> refused.
        msg_spl = encode_solana_v0_message(
            account_keys=[payer_pk, delegate_pk, dest_pk, spl_pk],
            num_required_signatures=1,
            num_readonly_signed=0,
            num_readonly_unsigned=1,
            recent_blockhash=blockhash,
            instructions=[(3, [2, 1, 0], struct.pack("<BQ", 4, SPL_U64_MAX))],
        )
        d_spl = decode_solana_message(msg_spl)
        self.assertEqual(d_spl.kind, "spl_approve")
        self.assertEqual(d_spl.spender, b58encode(delegate_pk))
        self.assertEqual(d_spl.grant_amount, SPL_U64_MAX)
        self.assertTrue(d_spl.grant_unlimited)

        req_spl = build_request_from_bytes(
            chain_family="solana",
            chain_id="mainnet-beta",
            account=b58encode(payer_pk),
            payload_bytes=msg_spl,
            simulations=_sim_pair(
                chain_id="mainnet-beta", account=b58encode(payer_pk), payload=msg_spl, simulated_at=self.now
            ),
        )
        dec_spl = evaluate_decoded_request(
            req_spl, ctx_sol, self.config, now=self.now, reviewed_at=self.now, expires_at=self.now + 60
        )
        self.assertEqual(dec_spl.verdict, "refuse")
        self.assertEqual(dec_spl.reason, "unlimited_grant_unknown_spender")

        # 3. Trailing byte on Solana v0 message refused.
        with self.assertRaises(DecodeError) as exc_ctx:
            decode_solana_message(msg_spl + b"\x01")
        self.assertEqual(exc_ctx.exception.code, "solana_msg_trailing_bytes")

    def test_eip7702_value_mismatch_and_grant_field_leak_refused(self) -> None:
        ctx = ActiveContext("evm", "1", self.account, 1, self.session_id, 1, 1)
        tx_100_eth = encode_evm_eip7702_tx(
            chain_id=1,
            nonce=3,
            max_priority_fee=1,
            max_fee=10,
            gas_limit=80_000,
            to=self.recipient,
            value=100 * 10**18,
            authorizations=[(1, self.delegate, 0)],
        )
        spoofed_7702 = SigningRequest(
            kind="eip7702_authorization",
            chain_family="evm",
            chain_id="1",
            account=self.account,
            payload_bytes=tx_100_eth,
            recipient=self.recipient,
            value_units=0,
            eip7702_authorizations=((1, self.delegate),),
            simulations=_sim_pair(chain_id="1", account=self.account, payload=tx_100_eth, simulated_at=self.now),
        )
        dec = evaluate_decoded_request(
            spoofed_7702, ctx, self.config, now=self.now, reviewed_at=self.now, expires_at=self.now + 60
        )
        self.assertEqual(dec.verdict, "refuse")
        self.assertEqual(dec.reason, "payload_field_mismatch:value_units")

        # Grant kinds must also reject spoofed recipient / value_units.
        tx_approve = encode_evm_eip1559_tx(
            chain_id=1,
            nonce=4,
            max_priority_fee=1,
            max_fee=10,
            gas_limit=60_000,
            to=self.token_a,
            value=0,
            data=encode_erc20_approve_calldata(self.spender, 500),
        )
        spoofed_grant_recipient = SigningRequest(
            kind="erc20_approve",
            chain_family="evm",
            chain_id="1",
            account=self.account,
            payload_bytes=tx_approve,
            recipient=self.recipient,
            spender=self.spender,
            grant_amount=500,
            simulations=_sim_pair(chain_id="1", account=self.account, payload=tx_approve, simulated_at=self.now),
        )
        ok_r, reason_r, _ = verify_request_matches_bytes(spoofed_grant_recipient)
        self.assertFalse(ok_r)
        self.assertEqual(reason_r, "payload_field_mismatch:recipient")

        spoofed_grant_val = SigningRequest(
            kind="erc20_approve",
            chain_family="evm",
            chain_id="1",
            account=self.account,
            payload_bytes=tx_approve,
            spender=self.spender,
            grant_amount=500,
            value_units=999,
            simulations=_sim_pair(chain_id="1", account=self.account, payload=tx_approve, simulated_at=self.now),
        )
        ok_v, reason_v, _ = verify_request_matches_bytes(spoofed_grant_val)
        self.assertFalse(ok_v)
        self.assertEqual(reason_v, "payload_field_mismatch:value_units")

    def test_offchain_eip712_disguised_tx_bytes_refused_and_canonical_binding_allowed(self) -> None:
        ctx = ActiveContext("evm", "1", self.account, 1, self.session_id, 1, 1)
        attack_tx = encode_evm_eip1559_tx(
            chain_id=1,
            nonce=9,
            max_priority_fee=1,
            max_fee=10,
            gas_limit=80_000,
            to=self.token_a,
            value=0,
            data=encode_erc20_approve_calldata(self.unknown_spender, UINT256_MAX),
        )
        domain = {"name": "Mail", "version": "1", "chainId": 1, "verifyingContract": self.recipient}
        msg = {"from": self.account, "contents": "Hello"}
        disguised = SigningRequest(
            kind="eip712_typed_message",
            chain_family="evm",
            chain_id="1",
            account=self.account,
            payload_bytes=attack_tx,
            eip712_domain=domain,
            eip712_primary_type="Mail",
            eip712_message=msg,
        )
        dec_bad = evaluate_decoded_request(
            disguised, ctx, self.config, now=self.now, reviewed_at=self.now, expires_at=self.now + 60
        )
        self.assertEqual(dec_bad.verdict, "refuse")
        self.assertEqual(dec_bad.reason, "payload_field_mismatch:eip712_payload_bytes")

        canonical_bytes = encode_eip712_canonical_payload(domain, "Mail", msg)
        valid_eip712 = SigningRequest(
            kind="eip712_typed_message",
            chain_family="evm",
            chain_id="1",
            account=self.account,
            payload_bytes=canonical_bytes,
            eip712_domain=domain,
            eip712_primary_type="Mail",
            eip712_message=msg,
        )
        dec_ok = evaluate_decoded_request(
            valid_eip712, ctx, self.config, now=self.now, reviewed_at=self.now, expires_at=self.now + 60
        )
        self.assertEqual(dec_ok.verdict, "allow")

        disguised_arb = SigningRequest(
            kind="arbitrary_payload",
            chain_family="evm",
            chain_id="1",
            account=self.account,
            payload_bytes=attack_tx,
        )
        dec_arb = evaluate_decoded_request(
            disguised_arb, ctx, self.config, now=self.now, reviewed_at=self.now, expires_at=self.now + 60
        )
        self.assertEqual(dec_arb.verdict, "refuse")
        self.assertEqual(dec_arb.reason, "payload_field_mismatch:disguised_transaction")

    def test_solana_dual_advance_nonce_and_approve_checked_refused(self) -> None:
        payer_pk = b"\x11" * 32
        foreign_pk = b"\x99" * 32
        recipient_pk = b"\x22" * 32
        nonce_pk = b"\x33" * 32
        mint_pk = b"\x44" * 32
        delegate_pk = b"\x55" * 32
        sys_pk = _b58decode_32(SOLANA_SYSTEM_PROGRAM)
        spl_pk = _b58decode_32(SOLANA_SPL_TOKEN_PROGRAM)
        spl22_pk = _b58decode_32(SOLANA_SPL_TOKEN_2022_PROGRAM)
        blockhash = b"\xaa" * 32

        # Dual AdvanceNonceAccount (foreign at ix[0], payer at ix[1]) must be rejected.
        dual_nonce_msg = encode_solana_v0_message(
            num_required_signatures=2,
            num_readonly_signed=0,
            num_readonly_unsigned=1,
            account_keys=[payer_pk, foreign_pk, recipient_pk, nonce_pk, sys_pk],
            recent_blockhash=blockhash,
            instructions=[
                (4, [3, 3, 1], struct.pack("<I", 4)),
                (4, [3, 3, 0], struct.pack("<I", 4)),
                (4, [0, 2], struct.pack("<IQ", 2, 100)),
            ],
        )
        with self.assertRaises(DecodeError) as cm_nonce:
            decode_solana_message(dual_nonce_msg)
        self.assertEqual(cm_nonce.exception.code, "solana_invalid_durable_nonce_position")

        # SPL Token and Token-2022 ApproveChecked (tag 13, u64::MAX, unknown delegate) must be refused.
        ctx_sol = ActiveContext("solana", "mainnet-beta", b58encode(payer_pk), 1, self.session_id, 1, 1)
        for prog_pk in (spl_pk, spl22_pk):
            msg_ac = encode_solana_v0_message(
                num_required_signatures=1,
                num_readonly_signed=0,
                num_readonly_unsigned=1,
                account_keys=[payer_pk, nonce_pk, mint_pk, delegate_pk, prog_pk],
                recent_blockhash=blockhash,
                instructions=[(4, [1, 2, 3, 0], struct.pack("<BQB", 13, SPL_U64_MAX, 6))],
            )
            dec_ac_payload = decode_solana_message(msg_ac)
            self.assertEqual(dec_ac_payload.kind, "spl_approve")
            self.assertEqual(dec_ac_payload.contract, b58encode(mint_pk))
            self.assertEqual(dec_ac_payload.spender, b58encode(delegate_pk))
            self.assertTrue(dec_ac_payload.grant_unlimited)
            req_ac = build_request_from_bytes(
                chain_family="solana",
                chain_id="mainnet-beta",
                account=b58encode(payer_pk),
                payload_bytes=msg_ac,
                simulations=_sim_pair(
                    chain_id="mainnet-beta", account=b58encode(payer_pk), payload=msg_ac, simulated_at=self.now
                ),
            )
            res_ac = evaluate_decoded_request(
                req_ac, ctx_sol, self.config, now=self.now, reviewed_at=self.now, expires_at=self.now + 60
            )
            self.assertEqual(res_ac.verdict, "refuse")
            self.assertEqual(res_ac.reason, "unlimited_grant_unknown_spender")

            # Spoofing Asset(contract=<wrong_mint>) on ApproveChecked must fail asset_contract binding.
            spoofed_mint = b58encode(b"\x77" * 32)
            req_ac_spoof = dataclasses.replace(
                req_ac,
                asset=Asset(chain="mainnet-beta", contract=spoofed_mint, token_id="", standard="SPL"),
            )
            res_ac_spoof = evaluate_decoded_request(
                req_ac_spoof, ctx_sol, self.config, now=self.now, reviewed_at=self.now, expires_at=self.now + 60
            )
            self.assertEqual(res_ac_spoof.verdict, "refuse")
            self.assertEqual(res_ac_spoof.reason, "payload_field_mismatch:asset_contract")

    def test_evm_permit2_approve_and_increase_allowance_grants_refused(self) -> None:
        ctx = ActiveContext("evm", "1", self.account, 1, self.session_id, 1, 1)
        # 1. Permit2 on-chain approve(token, unknown_spender, uint160_max, exp)
        uint160_max = (1 << 160) - 1
        permit2_data = (
            bytes.fromhex("87517c45")
            + (b"\x00" * 12) + bytes.fromhex(self.token_a[2:])
            + (b"\x00" * 12) + bytes.fromhex(self.unknown_spender[2:])
            + uint160_max.to_bytes(32, "big")
            + (1_800_000_000).to_bytes(32, "big")
        )
        tx_p2 = encode_evm_eip1559_tx(
            chain_id=1, nonce=10, max_priority_fee=1, max_fee=10, gas_limit=90_000,
            to=self.token_b, value=0, data=permit2_data,
        )
        req_p2 = build_request_from_bytes(
            chain_family="evm", chain_id="1", account=self.account, payload_bytes=tx_p2,
            simulations=_sim_pair(chain_id="1", account=self.account, payload=tx_p2, simulated_at=self.now),
        )
        dec_p2 = evaluate_decoded_request(
            req_p2, ctx, self.config, now=self.now, reviewed_at=self.now, expires_at=self.now + 60
        )
        self.assertEqual(dec_p2.verdict, "refuse")
        self.assertEqual(dec_p2.reason, "unlimited_grant_unknown_spender")

        # 2. ERC-20 increaseAllowance(unknown_spender, UINT256_MAX)
        inc_data = (
            bytes.fromhex("39509351")
            + (b"\x00" * 12) + bytes.fromhex(self.unknown_spender[2:])
            + UINT256_MAX.to_bytes(32, "big")
        )
        tx_inc = encode_evm_eip1559_tx(
            chain_id=1, nonce=11, max_priority_fee=1, max_fee=10, gas_limit=90_000,
            to=self.token_a, value=0, data=inc_data,
        )
        req_inc = build_request_from_bytes(
            chain_family="evm", chain_id="1", account=self.account, payload_bytes=tx_inc,
            simulations=_sim_pair(chain_id="1", account=self.account, payload=tx_inc, simulated_at=self.now),
        )
        dec_inc = evaluate_decoded_request(
            req_inc, ctx, self.config, now=self.now, reviewed_at=self.now, expires_at=self.now + 60
        )
        self.assertEqual(dec_inc.verdict, "refuse")
        self.assertEqual(dec_inc.reason, "unlimited_grant_unknown_spender")

    def test_tezos_tz5_1312_byte_pubkey_and_fa2_update_operators(self) -> None:
        branch = b"\x01" * 32
        source_pkh = b"\x00" + b"\x11" * 20
        # 1. tz5 reveal with 32-byte placeholder fails; 1312-byte ML-DSA-44 key succeeds.
        reveal_hdr = branch + b"\x6b" + b"\x04" + b"\x22" * 20 + b"\x01\x01\x01\x01" + b"\x04"
        with self.assertRaises(DecodeError) as cm_tz5:
            decode_tezos_unsigned_op(reveal_hdr + b"\xaa" * 32)
        self.assertEqual(cm_tz5.exception.code, "tezos_reveal_pk_truncated")

        d_tz5 = decode_tezos_unsigned_op(reveal_hdr + b"\xaa" * 1312)
        self.assertEqual(d_tz5.kind, "tezos_reveal")
        self.assertTrue((d_tz5.source or "").startswith("tz5"))

        # 2. FA2 update_operators (add_operator) decodes operator as spender and passes policy cleanly.
        kt1_dest = b"\x01" + b"\x33" * 20 + b"\x00"
        owner_bytes = b"\x00" + source_pkh  # 22-byte contract encoding
        operator_bytes = b"\x00\x00" + b"\x44" * 20
        micheline_body = (
            b"\x05\x05"  # Left (add_operator)
            + b"\x07\x07"  # Pair
            + b"\x0a" + struct.pack(">I", len(owner_bytes)) + owner_bytes
            + b"\x07\x07"  # Pair
            + b"\x0a" + struct.pack(">I", len(operator_bytes)) + operator_bytes
            + b"\x00\x00"  # int 0 (token_id)
        )
        micheline_seq = b"\x02" + struct.pack(">I", len(micheline_body)) + micheline_body
        ep_name = b"update_operators"
        fa2_op = (
            branch
            + b"\x6c"
            + source_pkh
            + b"\x01\x01\x01\x01\x00"  # fee=1, counter=1, gas=1, storage=1, amount=0
            + kt1_dest
            + b"\xff"  # has_params
            + b"\xff" + bytes([len(ep_name)]) + ep_name
            + struct.pack(">I", len(micheline_seq))
            + micheline_seq
        )
        d_fa2 = decode_tezos_unsigned_op(fa2_op)
        self.assertEqual(d_fa2.kind, "fa2_update_operators")
        self.assertIsNotNone(d_fa2.spender)
        self.assertTrue((d_fa2.spender or "").startswith("tz1"))
        self.assertTrue(d_fa2.grant_unlimited)
        self.assertFalse(d_fa2.grant_revocation)

        assert d_fa2.source is not None
        ctx_xtz = ActiveContext("tezos", "NetXdQprcVkpaWU", d_fa2.source, 1, self.session_id, 1, 1)
        req_fa2 = build_request_from_bytes(
            chain_family="tezos",
            chain_id="NetXdQprcVkpaWU",
            account=d_fa2.source,
            payload_bytes=fa2_op,
            simulations=_sim_pair(
                chain_id="NetXdQprcVkpaWU", account=d_fa2.source, payload=fa2_op, simulated_at=self.now
            ),
            tezos_protocol_reads=(
                TezosProtocolCapabilities("p1", "NetXdQprcVkpaWU", b"\xb1" * 32, "PsUshuai", tz5_account_enable=True),
                TezosProtocolCapabilities("p2", "NetXdQprcVkpaWU", b"\xb1" * 32, "PsUshuai", tz5_account_enable=True),
            ),
        )
        dec_fa2 = evaluate_decoded_request(
            req_fa2, ctx_xtz, self.config, now=self.now, reviewed_at=self.now, expires_at=self.now + 60
        )
        # Unknown FA2 operator -> refused as unlimited_grant_unknown_spender (NOT invalid_grant_spender!).
        self.assertEqual(dec_fa2.verdict, "refuse")
        self.assertEqual(dec_fa2.reason, "unlimited_grant_unknown_spender")

    def test_signing_approval_model_archive_and_trace_conformance(self) -> None:
        spec = importlib.util.spec_from_file_location("signing_approval_check", SIGNING_MODEL_CHECK)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        mod.check_archive()
        traces = mod.record_and_validate_traces()
        self.assertEqual(len(traces), 4)


if __name__ == "__main__":
    unittest.main()
