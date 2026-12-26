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

    def test_offchain_eip712_disguised_tx_bytes_refused(self) -> None:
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
        self.assertEqual(dec_bad.reason, "payload_decode_error:eip712_not_decoded")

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
            to="0x000000000022d473030f116ddee9f6b43ac78ba3", value=0, data=permit2_data,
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

        with self.assertRaises(DecodeError) as cm_flag:
            decode_tezos_unsigned_op(reveal_hdr + b"\xaa" * 1312)
        self.assertEqual(cm_flag.exception.code, "tezos_reveal_proof_flag_truncated")

        d_tz5 = decode_tezos_unsigned_op(reveal_hdr + b"\xaa" * 1312 + b"\x00")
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


class DecoderBypassRegressionTests(unittest.TestCase):
    """Bytes that do one thing must not be approved with a review that says another."""

    ACCOUNT = "0x" + "11" * 20
    RECIPIENT = "0x" + "22" * 20
    UNKNOWN = "0x" + "44" * 20
    TOKEN = "0x" + "aa" * 20
    DELEGATE = "0x" + "55" * 20
    NOW = 1_700_000_000

    def _evaluate(self, request: SigningRequest):
        ctx = ActiveContext(request.chain_family, request.chain_id, request.account, 1, b"\x33" * 32, 1, 1)
        config = PolicyConfig(
            curated_eip7702_delegates=frozenset({("1", self.DELEGATE)}),
            web_native_limit_units=10_000,
        )
        return evaluate_decoded_request(
            request, ctx, config, now=self.NOW, reviewed_at=self.NOW, expires_at=self.NOW + 60
        )

    def _build(self, family, chain_id: str, account: str, payload: bytes, **evidence) -> SigningRequest:
        return build_request_from_bytes(
            chain_family=family,
            chain_id=chain_id,
            account=account,
            payload_bytes=payload,
            simulations=_sim_pair(chain_id=chain_id, account=account, payload=payload, simulated_at=self.NOW),
            **evidence,
        )

    def _evm(self, **overrides) -> bytes:
        tx = {
            "chain_id": 1, "nonce": 1, "max_priority_fee": 1, "max_fee": 10,
            "gas_limit": 60_000, "to": self.TOKEN, "value": 0, "data": b"",
        }
        return encode_evm_eip1559_tx(**(tx | overrides))

    def _solana(self, *instructions: tuple[int, list[int], bytes]) -> bytes:
        # 0 payer, 1 recipient or delegate, 2 token or nonce account, 3 foreign authority, 4 System, 5 SPL Token
        return encode_solana_v0_message(
            account_keys=[
                b"\x11" * 32, b"\x22" * 32, b"\x33" * 32, b"\x77" * 32,
                _b58decode_32(SOLANA_SYSTEM_PROGRAM), _b58decode_32(SOLANA_SPL_TOKEN_PROGRAM),
            ],
            num_required_signatures=1,
            num_readonly_signed=0,
            num_readonly_unsigned=2,
            recent_blockhash=b"\x99" * 32,
            instructions=list(instructions),
        )

    def test_eip712_is_refused_because_the_digest_cannot_be_checked(self) -> None:
        domain, message = {"name": "App", "chainId": 1}, {"contents": "hello"}
        as_json = json.dumps(
            {"domain": domain, "message": message, "primaryType": "Mail"}, sort_keys=True, separators=(",", ":")
        ).encode()
        for payload in (b"\x19\x01" + as_json, b"\x19\x01" + b"\x77" * 64):
            decision = self._evaluate(
                SigningRequest(
                    kind="eip712_typed_message", chain_family="evm", chain_id="1", account=self.ACCOUNT,
                    payload_bytes=payload, eip712_domain=domain, eip712_primary_type="Mail", eip712_message=message,
                )
            )
            self.assertEqual(decision.reason, "payload_decode_error:eip712_not_decoded")

    def test_fields_the_bytes_do_not_carry_are_refused(self) -> None:
        native = self._build("evm", "1", self.ACCOUNT, self._evm(to=self.RECIPIENT, value=5))
        approve = self._build(
            "evm", "1", self.ACCOUNT, self._evm(data=encode_erc20_approve_calldata(self.UNKNOWN, 500))
        )
        call = self._build("evm", "1", self.ACCOUNT, self._evm(data=b"\xd5\x05\xac\xcf" + b"\x00" * 224))
        usdc = Asset("1", self.TOKEN, "0", "ERC-20")
        for request, field_name, value, reason in (
            (native, "asset", usdc, "asset_contract"),
            (approve, "asset", dataclasses.replace(usdc, token_id="7"), "asset_token_id"),
            (approve, "grant_expiry", self.NOW + 10, "grant_expiry"),
            (approve, "decoded_facts", (), "decoded_facts"),
            (call, "decoded_entrypoint", "claimRewards", "decoded_entrypoint"),
        ):
            with self.subTest(field=field_name, kind=request.kind):
                self.assertNotEqual(self._evaluate(request).verdict, "refuse")
                decision = self._evaluate(dataclasses.replace(request, **{field_name: value}))
                self.assertEqual(decision.reason, f"payload_field_mismatch:{reason}")
        for token_id in ("", "0"):  # both spellings of "this token has no IDs"
            honest = dataclasses.replace(approve, asset=dataclasses.replace(usdc, token_id=token_id))
            self.assertNotEqual(self._evaluate(honest).verdict, "refuse")

    def test_unknown_calls_require_ios_and_show_the_raw_call(self) -> None:
        # permit(address,address,uint256,uint256,uint8,bytes32,bytes32), clean simulations, zero value
        data = b"\xd5\x05\xac\xcf" + b"\x00" * 224
        evm = self._evaluate(self._build("evm", "1", self.ACCOUNT, self._evm(data=data)))
        self.assertEqual((evm.verdict, evm.requires_ios), ("allow", True))
        self.assertEqual(evm.display["decoded"]["calldata"], "0x" + data.hex())

        payer = b58encode(b"\x11" * 32)
        withdraw = self._solana((3, [2, 1, 0], struct.pack("<IQ", 4, 500 * 10**9)))
        sol = self._evaluate(self._build("solana", "mainnet-beta", payer, withdraw))
        self.assertEqual((sol.verdict, sol.requires_ios), ("allow", True))
        self.assertEqual(sol.display["decoded"]["native_value"], "not decoded")
        self.assertEqual(sol.display["decoded"]["instruction_data"], "0x040000000088526a74000000")

    def test_review_shows_fee_and_token(self) -> None:
        costly = self._build("evm", "1", self.ACCOUNT, self._evm(to=self.RECIPIENT, value=1, max_fee=10**16))
        self.assertEqual(self._evaluate(costly).display["decoded"]["max_fee_wei"], str(60_000 * 10**16))
        approve = self._evm(data=encode_erc20_approve_calldata(self.UNKNOWN, 500))
        display = self._evaluate(self._build("evm", "1", self.ACCOUNT, approve)).display
        self.assertEqual(display["decoded"]["token_contract"], self.TOKEN)
        synthetic = json.loads(TEZOS_SYNTHETIC_PATH.read_text())
        tezos = decode_tezos_unsigned_op(bytes.fromhex(synthetic["destinations"]["tz1"]["expected"]))
        self.assertEqual(dict(tezos.facts), {"fee_mutez": "500", "gas_limit": "1500", "storage_limit": "0", "max_cost_mutez": "500"})
        spl = decode_solana_message(self._solana((5, [2, 1, 0], struct.pack("<BQ", 4, 5))))
        self.assertEqual(dict(spl.facts)["token_account"], b58encode(b"\x33" * 32))

    def test_high_evm_network_cost_requires_ios(self) -> None:
        at_limit = {"to": self.RECIPIENT, "value": 1, "gas_limit": 25_000, "max_fee": 8 * 10**10}
        for name, change, expected in (
            ("at the limit", {}, ("allow", False, ())),
            ("one more gas", {"gas_limit": 25_001}, ("allow_with_warnings", True, ("high_network_cost",))),
            ("fee typed in ether", {"max_fee": 10**18}, ("allow_with_warnings", True, ("high_network_cost",))),
        ):
            with self.subTest(name):
                decision = self._evaluate(self._build("evm", "1", self.ACCOUNT, self._evm(**(at_limit | change))))
                self.assertEqual((decision.verdict, decision.requires_ios, decision.warnings), expected)

        # Without a configured limit every cost needs iOS.
        ctx = ActiveContext("evm", "1", self.ACCOUNT, 1, b"\x33" * 32, 1, 1)
        no_limits = PolicyConfig(web_native_limit_units=10_000, web_network_cost_limits={})
        cheap = self._build("evm", "1", self.ACCOUNT, self._evm(**at_limit))
        decision = evaluate_decoded_request(
            cheap, ctx, no_limits, now=self.NOW, reviewed_at=self.NOW, expires_at=self.NOW + 60
        )
        self.assertTrue(decision.requires_ios)

        # The web session alone cannot get the signature.
        request = self._build("evm", "1", self.ACCOUNT, self._evm(**(at_limit | {"max_fee": 10**18})))
        approval = self._evaluate(request).approval
        assert approval is not None
        config = PolicyConfig(web_native_limit_units=10_000)
        self.assertEqual(
            verify_decoded_approval(approval, request, ctx, config, now=self.NOW), (False, "ios_confirmation_required")
        )

    def test_high_tezos_network_cost_requires_ios(self) -> None:
        def zarith(value: int) -> bytes:
            out = bytearray()
            while value > 0x7F:
                out.append(value & 0x7F | 0x80)
                value >>= 7
            return bytes(out + bytes([value]))

        synthetic = json.loads(TEZOS_SYNTHETIC_PATH.read_text())
        source = synthetic["transaction"]["source"]
        vector = bytes.fromhex(synthetic["destinations"]["tz1"]["expected"])
        branch, tagged_source = vector[:32], vector[33 : 33 + 21]
        chain_id = "NetXdQprcVkpaWU"
        reads = (
            TezosProtocolCapabilities("p1", chain_id, b"\xb1" * 32, "PsUshuai", tz5_account_enable=True),
            TezosProtocolCapabilities("p2", chain_id, b"\xb1" * 32, "PsUshuai", tz5_account_enable=True),
        )
        transfer = (b"\x6c", b"\x01\x00\x00" + b"\x22" * 20 + b"\x00")  # 1 mutez, no parameters
        reveal = (b"\x6b", b"\x00" + b"\x33" * 32 + b"\x00")  # no proof
        delegation = (b"\x6e", b"\xff\x00" + b"\x22" * 20)
        for (tag, tail), fee, storage_limit, high in (
            (transfer, 500, 277, False),  # ordinary transfer that creates the recipient's account
            (transfer, 10**6, 0, False),
            (transfer, 10**6 + 1, 0, True),
            (transfer, 0, 4_000, False),
            (transfer, 0, 4_001, True),  # the fee is zero, the storage burn is not
            (reveal, 0, 4_000, False),
            (reveal, 0, 4_001, True),
            (delegation, 0, 4_000, False),
            (delegation, 0, 4_001, True),
        ):
            with self.subTest(tag=tag, fee=fee, storage_limit=storage_limit):
                costs = b"".join(zarith(n) for n in (fee, 1, 1_500, storage_limit))
                payload = branch + tag + tagged_source + costs + tail
                decision = self._evaluate(self._build("tezos", chain_id, source, payload, tezos_protocol_reads=reads))
                self.assertEqual(decision.reason, "ok")
                self.assertEqual("high_network_cost" in decision.warnings, high)
                self.assertEqual(decision.requires_ios, high or tag == b"\x6e")  # a delegation always needs iOS

    def test_solana_priority_fee_cannot_pass_on_the_web_alone(self) -> None:
        price = (2, [], b"\x03" + struct.pack("<Q", 10**15))  # ComputeBudget SetComputeUnitPrice

        def message(*instructions: tuple[int, list[int], bytes]) -> bytes:
            return encode_solana_v0_message(
                account_keys=[
                    b"\x11" * 32, b"\x22" * 32,
                    _b58decode_32("ComputeBudget111111111111111111111111111111"), _b58decode_32(SOLANA_SYSTEM_PROGRAM),
                ],
                num_required_signatures=1, num_readonly_signed=0, num_readonly_unsigned=2,
                recent_blockhash=b"\x99" * 32, instructions=list(instructions),
            )

        transfer = (3, [0, 1], struct.pack("<IQ", 2, 500))
        for instructions in ((price, transfer), (transfer, price)):
            with self.assertRaises(DecodeError) as caught:
                decode_solana_message(message(*instructions))
            self.assertEqual(caught.exception.code, "solana_multiple_action_instructions")
        alone = self._build("solana", "mainnet-beta", b58encode(b"\x11" * 32), message(price))
        self.assertTrue(self._evaluate(alone).requires_ios)

    def test_approving_token_id_zero_is_not_shown_as_a_revocation(self) -> None:
        payload = self._evm(data=encode_erc20_approve_calldata(self.UNKNOWN, 0))
        decision = self._evaluate(self._build("evm", "1", self.ACCOUNT, payload))
        self.assertFalse(decision.display["revocation"])
        self.assertIn("unknown_spender", decision.warnings)

    def test_permit2_selector_is_only_trusted_on_permit2(self) -> None:
        words = [int(self.TOKEN, 16), int(self.UNKNOWN, 16), 5, self.NOW + 999]
        data = b"\x87\x51\x7c\x45" + b"".join(word.to_bytes(32, "big") for word in words)
        permit2 = decode_evm_unsigned_tx(self._evm(to="0x000000000022d473030f116ddee9f6b43ac78ba3", data=data))
        self.assertEqual((permit2.kind, permit2.grant_expiry), ("erc20_approve", self.NOW + 999))
        other = decode_evm_unsigned_tx(self._evm(to=self.UNKNOWN, data=data))
        self.assertEqual((other.kind, other.recipient), ("unknown_contract_call", self.UNKNOWN))

    def test_unrecognised_system_and_token_instructions_are_refused(self) -> None:
        for name, instruction in {
            # The runtime ignores trailing bytes: the first three really move 500 SOL or approve u64::MAX.
            "transfer with trailing byte": (4, [0, 1], struct.pack("<IQ", 2, 500 * 10**9) + b"\x00"),
            "approve with trailing byte": (5, [2, 1, 0], struct.pack("<BQ", 4, SPL_U64_MAX) + b"\x00"),
            "approve checked with trailing byte": (5, [2, 3, 1, 0], struct.pack("<BQB", 13, SPL_U64_MAX, 6) + b"\x00"),
            "transfer checked": (5, [2, 3, 1, 0], struct.pack("<BQB", 12, SPL_U64_MAX, 6)),
            "authorize nonce": (4, [2, 0], struct.pack("<I", 7) + b"\x77" * 32),
        }.items():
            with self.subTest(name), self.assertRaises(DecodeError) as caught:
                decode_solana_message(self._solana(instruction))
            self.assertEqual(caught.exception.code, "solana_unsupported_native_instruction")

    def test_fa2_operator_shows_token_id_and_requires_own_tokens(self) -> None:
        def operation(owner: bytes) -> bytes:
            def text(raw: bytes) -> bytes:
                return b"\x0a" + len(raw).to_bytes(4, "big") + raw

            pair = b"\x07\x07" + text(owner) + b"\x07\x07" + text(b"\x00\x00" + b"\x44" * 20) + b"\x00\x87\x02"
            item = b"\x05\x05" + pair
            value = b"\x02" + len(item).to_bytes(4, "big") + item
            name = b"update_operators"
            return (
                b"\x42" * 32 + b"\x6c\x00" + b"\x17" * 20 + b"\x01" * 4 + b"\x00\x01" + b"\xa5" * 20 + b"\x00"
                + b"\xff\xff" + bytes([len(name)]) + name + len(value).to_bytes(4, "big") + value
            )

        decoded = decode_tezos_unsigned_op(operation(b"\x00\x00" + b"\x17" * 20))
        self.assertEqual((decoded.kind, dict(decoded.facts)["token_id"]), ("fa2_update_operators", "135"))
        with self.assertRaises(DecodeError) as caught:
            decode_tezos_unsigned_op(operation(b"\x00\x00" + b"\x18" * 20))
        self.assertEqual(caught.exception.code, "tezos_fa2_owner_not_source")

    def test_non_bytes_payload_is_refused_not_raised(self) -> None:
        native = self._build("evm", "1", self.ACCOUNT, self._evm(to=self.RECIPIENT, value=5))
        for payload in (None, bytearray(native.payload_bytes)):
            decision = self._evaluate(dataclasses.replace(native, payload_bytes=payload))  # type: ignore[arg-type]
            self.assertEqual(decision.reason, "payload_decode_error:payload_not_bytes")


if __name__ == "__main__":
    unittest.main()
