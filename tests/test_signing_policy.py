import hashlib
import json
import struct
import unittest
from dataclasses import replace
from pathlib import Path

from experiments.signing_policy.policy import (
    DOMAIN_SEPARATOR,
    EVM_UNLIMITED_THRESHOLD,
    MAX_APPROVAL_LIFETIME_SECS,
    PERMIT2_ALLOWANCE_UNLIMITED,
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
TEZOS_SYNTHETIC_PATH = ROOT / "experiments/tezos-encoding/synthetic.json"
TEZOS_SYNTHETIC = json.loads(TEZOS_SYNTHETIC_PATH.read_text())

NOW = 1_760_000_000
REVIEWED_AT = NOW
EXPIRES_AT = NOW + 90

DAPP_ORIGIN_A = "https://app-a.example"
DAPP_ORIGIN_B = "https://app-b.example"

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
SOL_INVALID_SHORT = "111111111111111111111111111111111"  # 33 '1's -> 33 zero bytes (not 32)

XTZ_TZ1_SOURCE = TEZOS_SYNTHETIC["transaction"]["source"]
XTZ_TZ1_DEST = TEZOS_SYNTHETIC["destinations"]["tz1"]["destination"]
XTZ_TZ4_SOURCE = "tz4FEDKB6iFtnFNpqdHdkQJ1scwLazRg9YAy"
XTZ_TZ4_BAD_CHECKSUM = "tz4F2fxv7s74393372583842758394827583"
XTZ_TZ5_SOURCE = TEZOS_SYNTHETIC["destinations"]["tz5"]["destination"]
XTZ_TZ5_DEST = TEZOS_SYNTHETIC["destinations"]["tz5"]["destination"]
XTZ_KT1_SPENDER = "KT1PWx2mnDueood7fEmfbBDKx1D9BAnnXitn"

XTZ_TX_TZ1_BYTES = bytes.fromhex(TEZOS_SYNTHETIC["destinations"]["tz1"]["expected"])
XTZ_TX_TZ5_BYTES = bytes.fromhex(TEZOS_SYNTHETIC["destinations"]["tz5"]["expected"])
# Replace the trailing 0x00 absent-parameters flag with present + default entrypoint + Micheline Unit
# (matches tests/check-tezos-encoding.cjs:134).
XTZ_TX_TZ5_EXPLICIT_UNIT_BYTES = XTZ_TX_TZ5_BYTES[:-1] + bytes.fromhex("ff0000000002030b")
XTZ_REVEAL_TZ4_BYTES = bytes.fromhex("42" * 32) + b"\x6b\x03" + b"\x44" * 20 + b"\xf4\x03\x01\xdc\x0b\x00\x03" + b"\x22" * 48
XTZ_REVEAL_TZ1_BYTES = bytes.fromhex("42" * 32) + b"\x6b\x00" + b"\x17" * 20 + b"\xf4\x03\x01\xdc\x0b\x00\x00" + b"\x22" * 32

# Faithful Solana legacy transaction message: 3-byte header + 3 account keys (32B each)
# + 32-byte recent blockhash + 1 SystemProgram::Transfer instruction (12 bytes).
SOL_TRANSFER_TX_BYTES = (
    b"\x01\x00\x01"
    + b"\x03"
    + b"\x06" * 32
    + b"\x07" * 32
    + b"\x00" * 32
    + b"\xaa" * 32
    + b"\x01\x02\x02\x00\x01\x0c"
    + struct.pack("<IQ", 2, 50)
)
SOL_SPL_APPROVE_TX_BYTES = (
    b"\x01\x00\x01"
    + b"\x03"
    + b"\x06" * 32
    + b"\x08" * 32
    + b"\x09" * 32
    + b"\xbb" * 32
    + b"\x01\x02\x02\x00\x01\x09"
    + b"\x04"
    + struct.pack("<Q", 1_000)
)
SOL_SPL_SET_AUTH_TX_BYTES = (
    b"\x01\x00\x01"
    + b"\x03"
    + b"\x06" * 32
    + b"\x08" * 32
    + b"\x09" * 32
    + b"\xcc" * 32
    + b"\x01\x02\x02\x00\x01\x23"
    + b"\x06\x02\x01"
    + b"\x55" * 32
)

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
    allow_tz4_delegate: bool = False,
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
        allow_tz4_delegate_enable=allow_tz4_delegate,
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


def _build_inventory_cases() -> dict[str, tuple[SigningRequest, ActiveContext, PolicyConfig]]:
    eth_ctx = _evm_ctx("1")
    base_ctx = _evm_ctx("8453")
    sol_ctx = _sol_ctx()
    xtz_ctx = _xtz_ctx(XTZ_TZ1_SOURCE)
    tz4_ctx = _xtz_ctx(XTZ_TZ4_SOURCE)
    tz5_ctx = _xtz_ctx(XTZ_TZ5_SOURCE)
    cfg = _default_config()
    opt_in_cfg = _default_config(
        unlimited_unknown_spender_opt_in_origins=frozenset({("1", DAPP_ORIGIN_A)})
    )

    p_7702_val = b"\x04\xf8\x10eip7702-with-value"
    p_7702 = b"\x04\xf8\x20eip7702-auth"
    p_erc20 = b"\x02\xf8\x20erc20-approve"
    p_nft = b"\x02\xf8\x20nft-approve-all"
    p_base_xfer = b"\x02\xf8\x20base-transfer"
    p_eth_xfer = b"\x02\xf8\x20eth-transfer"
    p_unknown_call = b"\x02\xf8\x20unknown-call"
    p_bound = b"\x02\xf8\x20erc20-approve-bound"
    delegation_bytes = (
        bytes.fromhex("42" * 32)
        + b"\x6e\x00"
        + b"\x17" * 20
        + b"\xf4\x03\x01\xdc\x0b\x00\xff\x03"
        + b"\x44" * 20
    )

    valid_mail = SigningRequest(
        kind="eip712_typed_message",
        chain_family="evm",
        chain_id="1",
        account=EVM_ACCOUNT,
        payload_bytes=b"eip712-mail",
        eip712_domain={"name": "Mail", "version": "1", "chainId": 1, "verifyingContract": EVM_RECIPIENT},
        eip712_primary_type="Mail",
        eip712_message={"from": EVM_ACCOUNT, "contents": "Hello"},
    )
    bounded_erc20 = SigningRequest(
        kind="erc20_approve",
        chain_family="evm",
        chain_id="1",
        account=EVM_ACCOUNT,
        payload_bytes=p_erc20,
        spender=EVM_CURATED_SPENDER,
        grant_amount=500,
        value_units=0,
        simulations=_sims(eth_ctx, p_erc20),
    )
    unlim_erc20 = replace(bounded_erc20, spender=EVM_UNKNOWN_SPENDER, grant_amount=UINT256_MAX)
    nft_grant = SigningRequest(
        kind="nft_approval",
        chain_family="evm",
        chain_id="1",
        account=EVM_ACCOUNT,
        payload_bytes=p_nft,
        spender=EVM_UNKNOWN_SPENDER,
        grant_unlimited=True,
        simulations=_sims(eth_ctx, p_nft),
    )
    sol_ordinary = SigningRequest(
        kind="native_transfer",
        chain_family="solana",
        chain_id="solana-mainnet",
        account=SOL_ACCOUNT,
        payload_bytes=SOL_TRANSFER_TX_BYTES,
        recipient=SOL_RECIPIENT,
        value_units=50,
        simulations=_sims(sol_ctx, SOL_TRANSFER_TX_BYTES),
    )
    sol_durable_ok = replace(
        sol_ordinary,
        solana_durable_nonce=True,
        solana_nonce_account=SOL_NONCE_ACCOUNT,
        solana_nonce_authority=SOL_ACCOUNT,
    )
    spl_ok = SigningRequest(
        kind="spl_approve",
        chain_family="solana",
        chain_id="solana-mainnet",
        account=SOL_ACCOUNT,
        payload_bytes=SOL_SPL_APPROVE_TX_BYTES,
        spender=SOL_CURATED_SPENDER,
        grant_amount=1_000,
        simulations=_sims(sol_ctx, SOL_SPL_APPROVE_TX_BYTES),
    )
    xtz_tz5_req = SigningRequest(
        kind="native_transfer",
        chain_family="tezos",
        chain_id=xtz_ctx.chain_id,
        account=XTZ_TZ1_SOURCE,
        payload_bytes=XTZ_TX_TZ5_BYTES,
        recipient=XTZ_TZ5_DEST,
        value_units=int(TEZOS_SYNTHETIC["transaction"]["amount"]),
        tezos_protocol_reads=_xtz_proto(xtz_ctx, tz5_enable=False),
        simulations=_sims(xtz_ctx, XTZ_TX_TZ5_BYTES),
    )
    tz4_reveal_missing = SigningRequest(
        kind="tezos_reveal",
        chain_family="tezos",
        chain_id=tz4_ctx.chain_id,
        account=XTZ_TZ4_SOURCE,
        payload_bytes=XTZ_REVEAL_TZ4_BYTES,
        tezos_operation_kind="reveal",
        tezos_tz4_proof=b"\x00" * 96,
        tezos_protocol_reads=_xtz_proto(tz4_ctx, admitted=("tz1", "tz4")),
        simulations=_sims(tz4_ctx, XTZ_REVEAL_TZ4_BYTES),
    )
    eth_xfer = SigningRequest(
        kind="native_transfer",
        chain_family="evm",
        chain_id="1",
        account=EVM_ACCOUNT,
        payload_bytes=p_eth_xfer,
        recipient=EVM_RECIPIENT,
        value_units=10,
        simulations=_sims(eth_ctx, p_eth_xfer),
    )
    s1, s2 = _sims(eth_ctx, p_eth_xfer)
    p1, p2 = _xtz_proto(xtz_ctx, tz5_enable=True)
    unknown_call = SigningRequest(
        kind="unknown_contract_call",
        chain_family="evm",
        chain_id="1",
        account=EVM_ACCOUNT,
        payload_bytes=p_unknown_call,
        recipient=EVM_RECIPIENT,
        value_units=25,
        decoded_entrypoint="deposit()",
        simulations=None,
    )
    asset = Asset("1", EVM_CURATED_SPENDER, "0", "ERC-20")

    return {
        "PRECEDENCE-01": (
            SigningRequest(
                kind="native_transfer",
                chain_family="evm",
                chain_id="1",
                account=EVM_ACCOUNT,
                payload_bytes=p_7702_val,
                recipient=EVM_RECIPIENT,
                value_units=10,
                eip7702_authorizations=((1, EVM_CURATED_DELEGATE),),
                simulations=_sims(eth_ctx, p_7702_val),
            ),
            eth_ctx,
            cfg,
        ),
        "PRECEDENCE-02": (
            SigningRequest(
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
            ),
            eth_ctx,
            cfg,
        ),
        "EIP712-01": (valid_mail, eth_ctx, cfg),
        "EIP712-02": (
            replace(valid_mail, eip712_domain={"name": "Mail", "version": "1", "chainId": 8453, "verifyingContract": EVM_RECIPIENT}),
            eth_ctx,
            cfg,
        ),
        "EIP712-03": (
            replace(valid_mail, eip712_domain={"name": "Safe\u202eEvil", "version": "1", "chainId": 1, "verifyingContract": EVM_RECIPIENT}),
            eth_ctx,
            cfg,
        ),
        "GRANT-01": (bounded_erc20, eth_ctx, cfg),
        "GRANT-02": (unlim_erc20, eth_ctx, cfg),
        "GRANT-03": (replace(unlim_erc20, dapp_origin=DAPP_ORIGIN_A), eth_ctx, opt_in_cfg),
        "GRANT-04": (nft_grant, eth_ctx, cfg),
        "GRANT-05": (replace(nft_grant, grant_unlimited=False, grant_revocation=True), eth_ctx, cfg),
        "GRANT-06": (
            SigningRequest(
                kind="eip712_permit",
                chain_family="evm",
                chain_id="8453",
                account=EVM_ACCOUNT,
                payload_bytes=b"permit2-batch",
                eip712_domain={"name": "Permit2", "chainId": 8453, "verifyingContract": EVM_RECIPIENT},
                eip712_primary_type="PermitBatch",
                eip712_message={
                    "spender": EVM_UNKNOWN_SPENDER,
                    "details": [{"token": EVM_RECIPIENT, "amount": PERMIT2_ALLOWANCE_UNLIMITED, "expiration": NOW + 3600}],
                },
            ),
            base_ctx,
            cfg,
        ),
        "GRANT-07": (
            SigningRequest(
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
            ),
            base_ctx,
            cfg,
        ),
        "GRANT-08": (
            SigningRequest(
                kind="eip712_permit",
                chain_family="evm",
                chain_id="8453",
                account=EVM_ACCOUNT,
                payload_bytes=b"permit2-transfer-from",
                eip712_domain={"name": "Permit2", "chainId": 8453, "verifyingContract": EVM_RECIPIENT},
                eip712_primary_type="PermitTransferFrom",
                eip712_message={
                    "permitted": {"token": EVM_RECIPIENT, "amount": UINT256_MAX},
                    "spender": EVM_UNKNOWN_SPENDER,
                    "nonce": 1,
                    "deadline": NOW + 3600,
                },
            ),
            base_ctx,
            cfg,
        ),
        "GRANT-09": (
            SigningRequest(
                kind="eip712_permit",
                chain_family="evm",
                chain_id="8453",
                account=EVM_ACCOUNT,
                payload_bytes=b"permit2-batch-transfer-from",
                eip712_domain={"name": "Permit2", "chainId": 8453, "verifyingContract": EVM_RECIPIENT},
                eip712_primary_type="PermitBatchTransferFrom",
                eip712_message={
                    "permitted": [
                        {"token": EVM_RECIPIENT, "amount": 100},
                        {"token": EVM_CURATED_SPENDER, "amount": UINT256_MAX},
                    ],
                    "spender": EVM_UNKNOWN_SPENDER,
                    "nonce": 4,
                    "deadline": NOW + 3600,
                },
            ),
            base_ctx,
            cfg,
        ),
        "GRANT-10": (
            SigningRequest(
                kind="eip712_typed_message",
                chain_family="evm",
                chain_id="1",
                account=EVM_ACCOUNT,
                payload_bytes=b"renamed-permit2-permitted",
                eip712_domain={"name": "CustomRouter", "chainId": 1, "verifyingContract": EVM_RECIPIENT},
                eip712_primary_type="SwapIntent",
                eip712_message={
                    "permitted": {"token": EVM_RECIPIENT, "amount": UINT256_MAX},
                    "spender": EVM_UNKNOWN_SPENDER,
                    "nonce": 5,
                    "deadline": NOW + 3600,
                },
            ),
            eth_ctx,
            cfg,
        ),
        "GRANT-11": (replace(bounded_erc20, grant_amount=None), eth_ctx, cfg),
        "GRANT-12": (replace(unlim_erc20, dapp_origin=DAPP_ORIGIN_B), eth_ctx, opt_in_cfg),
        "EIP7702-01": (
            SigningRequest(
                kind="eip7702_authorization",
                chain_family="evm",
                chain_id="1",
                account=EVM_ACCOUNT,
                payload_bytes=p_7702,
                eip7702_authorizations=((1, EVM_CURATED_DELEGATE),),
                simulations=_sims(eth_ctx, p_7702),
            ),
            eth_ctx,
            cfg,
        ),
        "EIP7702-02": (
            SigningRequest(
                kind="eip7702_authorization",
                chain_family="evm",
                chain_id="1",
                account=EVM_ACCOUNT,
                payload_bytes=p_7702,
                eip7702_authorizations=((0, EVM_CURATED_DELEGATE),),
                simulations=_sims(eth_ctx, p_7702),
            ),
            eth_ctx,
            cfg,
        ),
        "EIP7702-03": (
            SigningRequest(
                kind="eip7702_authorization",
                chain_family="evm",
                chain_id="8453",
                account=EVM_ACCOUNT,
                payload_bytes=p_7702,
                eip7702_authorizations=((8453, EVM_UNKNOWN_DELEGATE),),
                simulations=_sims(base_ctx, p_7702),
            ),
            base_ctx,
            cfg,
        ),
        "EIP7702-04": (
            SigningRequest(
                kind="eip7702_authorization",
                chain_family="evm",
                chain_id="8453",
                account=EVM_ACCOUNT,
                payload_bytes=p_7702,
                eip7702_authorizations=((8453, ZERO_EVM_ADDRESS),),
                simulations=_sims(base_ctx, p_7702),
            ),
            base_ctx,
            cfg,
        ),
        "EVM-AMBIGUITY-01": (
            SigningRequest(
                kind="native_transfer",
                chain_family="evm",
                chain_id="8453",
                account=EVM_ACCOUNT,
                payload_bytes=p_base_xfer,
                recipient=EVM_RECIPIENT,
                value_units=10,
                simulations=_sims(base_ctx, p_base_xfer),
            ),
            base_ctx,
            cfg,
        ),
        "EVM-AMBIGUITY-02": (
            SigningRequest(
                kind="native_transfer",
                chain_family="evm",
                chain_id="8453",
                account=EVM_ACCOUNT,
                payload_bytes=p_base_xfer,
                recipient=EVM_RECIPIENT,
                value_units=10,
                simulations=_sims(base_ctx, p_base_xfer),
            ),
            eth_ctx,
            cfg,
        ),
        "SOL-01": (sol_ordinary, sol_ctx, cfg),
        "SOL-02": (sol_durable_ok, sol_ctx, cfg),
        "SOL-03": (replace(sol_durable_ok, solana_nonce_authority=SOL_FOREIGN_AUTH), sol_ctx, cfg),
        "SOL-04": (spl_ok, sol_ctx, cfg),
        "SOL-05": (replace(spl_ok, spender=SOL_UNKNOWN_SPENDER, grant_amount=SPL_U64_MAX), sol_ctx, cfg),
        "SOL-06": (
            SigningRequest(
                kind="spl_set_authority",
                chain_family="solana",
                chain_id="solana-mainnet",
                account=SOL_ACCOUNT,
                payload_bytes=SOL_SPL_SET_AUTH_TX_BYTES,
                spender=SOL_UNKNOWN_SPENDER,
                simulations=_sims(sol_ctx, SOL_SPL_SET_AUTH_TX_BYTES),
            ),
            sol_ctx,
            cfg,
        ),
        "SOL-07": (replace(sol_ordinary, recipient=SOL_INVALID_SHORT), sol_ctx, cfg),
        "XTZ-01": (xtz_tz5_req, xtz_ctx, cfg),
        "XTZ-02": (replace(xtz_tz5_req, tezos_protocol_reads=_xtz_proto(xtz_ctx, tz5_enable=True)), xtz_ctx, cfg),
        "XTZ-03": (tz4_reveal_missing, tz4_ctx, cfg),
        "XTZ-04": (replace(tz4_reveal_missing, tezos_tz4_proof=b"\xab" * 96), tz4_ctx, cfg),
        "XTZ-05": (
            SigningRequest(
                kind="native_transfer",
                chain_family="tezos",
                chain_id=tz5_ctx.chain_id,
                account=XTZ_TZ5_SOURCE,
                payload_bytes=XTZ_TX_TZ1_BYTES,
                recipient=XTZ_TZ1_DEST,
                value_units=10,
                tezos_protocol_reads=_xtz_proto(tz5_ctx, tz5_enable=True, admitted=("tz1",)),
                simulations=_sims(tz5_ctx, XTZ_TX_TZ1_BYTES),
            ),
            tz5_ctx,
            cfg,
        ),
        "XTZ-06": (
            SigningRequest(
                kind="fa2_update_operators",
                chain_family="tezos",
                chain_id=xtz_ctx.chain_id,
                account=XTZ_TZ1_SOURCE,
                payload_bytes=XTZ_TX_TZ1_BYTES,
                spender=XTZ_KT1_SPENDER,
                tezos_protocol_reads=_xtz_proto(xtz_ctx),
                simulations=_sims(xtz_ctx, XTZ_TX_TZ1_BYTES),
            ),
            xtz_ctx,
            cfg,
        ),
        "XTZ-07": (
            replace(xtz_tz5_req, tezos_protocol_reads=(p1, replace(p2, tz5_account_enable=False))),
            xtz_ctx,
            cfg,
        ),
        "XTZ-08": (
            SigningRequest(
                kind="native_transfer",
                chain_family="tezos",
                chain_id=tz5_ctx.chain_id,
                account=XTZ_TZ5_SOURCE,
                payload_bytes=XTZ_TX_TZ1_BYTES,
                recipient=XTZ_TZ1_DEST,
                value_units=10,
                tezos_protocol_reads=_xtz_proto(tz5_ctx, tz5_enable=False, admitted=("tz1", "tz5")),
                simulations=_sims(tz5_ctx, XTZ_TX_TZ1_BYTES),
            ),
            tz5_ctx,
            cfg,
        ),
        "XTZ-09": (
            SigningRequest(
                kind="tezos_delegation",
                chain_family="tezos",
                chain_id=xtz_ctx.chain_id,
                account=XTZ_TZ1_SOURCE,
                payload_bytes=delegation_bytes,
                spender=XTZ_TZ4_SOURCE,
                tezos_operation_kind="delegation",
                tezos_protocol_reads=_xtz_proto(xtz_ctx, allow_tz4_delegate=False),
                simulations=_sims(xtz_ctx, delegation_bytes),
            ),
            xtz_ctx,
            cfg,
        ),
        "XTZ-10": (
            SigningRequest(
                kind="tezos_delegation",
                chain_family="tezos",
                chain_id=xtz_ctx.chain_id,
                account=XTZ_TZ1_SOURCE,
                payload_bytes=delegation_bytes,
                spender=XTZ_TZ5_DEST,
                tezos_operation_kind="delegation",
                tezos_protocol_reads=_xtz_proto(xtz_ctx, tz5_enable=True),
                simulations=_sims(xtz_ctx, delegation_bytes),
            ),
            xtz_ctx,
            cfg,
        ),
        "XTZ-11": (
            SigningRequest(
                kind="tezos_reveal",
                chain_family="tezos",
                chain_id=xtz_ctx.chain_id,
                account=XTZ_TZ1_SOURCE,
                payload_bytes=XTZ_REVEAL_TZ1_BYTES,
                tezos_operation_kind="reveal",
                tezos_tz4_proof=b"\xab" * 96,
                tezos_protocol_reads=_xtz_proto(xtz_ctx),
                simulations=_sims(xtz_ctx, XTZ_REVEAL_TZ1_BYTES),
            ),
            xtz_ctx,
            cfg,
        ),
        "XTZ-12": (
            replace(tz4_reveal_missing, account=XTZ_TZ4_BAD_CHECKSUM, tezos_tz4_proof=b"\xab" * 96),
            _xtz_ctx(XTZ_TZ4_BAD_CHECKSUM),
            cfg,
        ),
        "SIM-01": (replace(eth_xfer, simulations=_sims(eth_ctx, p_eth_xfer, status="failed")), eth_ctx, cfg),
        "SIM-02": (replace(eth_xfer, simulations=_sims(eth_ctx, p_eth_xfer, simulated_at=NOW - 31)), eth_ctx, cfg),
        "SIM-03": (replace(eth_xfer, simulations=(s1, replace(s2, result_hash=b"\xff" * 32))), eth_ctx, cfg),
        "SIM-04": (replace(eth_xfer, simulations=_sims(eth_ctx, p_eth_xfer, state_changed=True)), eth_ctx, cfg),
        "SIM-05": (unknown_call, eth_ctx, cfg),
        "SIM-06": (unknown_call, eth_ctx, _default_config(no_simulation_native_limit_units=50)),
        "ARB-01": (
            SigningRequest(
                kind="arbitrary_payload",
                chain_family="evm",
                chain_id="1",
                account=EVM_ACCOUNT,
                payload_bytes=b"Sign in to Kukai on 2026-12-20",
                arbitrary_scheme="evm_personal_sign",
            ),
            eth_ctx,
            cfg,
        ),
        "ARB-02": (
            SigningRequest(
                kind="arbitrary_payload",
                chain_family="evm",
                chain_id="1",
                account=EVM_ACCOUNT,
                payload_bytes=b"\xaa" * 32,
                arbitrary_scheme="evm_personal_sign",
            ),
            eth_ctx,
            cfg,
        ),
        "ARB-03": (
            SigningRequest(
                kind="arbitrary_payload",
                chain_family="evm",
                chain_id="1",
                account=EVM_ACCOUNT,
                payload_bytes=b"\x02\xf8\x40" + b"\x01" * 64,
                arbitrary_scheme="evm_personal_sign",
            ),
            eth_ctx,
            cfg,
        ),
        "ARB-04": (
            SigningRequest(
                kind="arbitrary_payload",
                chain_family="tezos",
                chain_id=xtz_ctx.chain_id,
                account=XTZ_TZ1_SOURCE,
                payload_bytes=b"\x05\x01\x00\x00\x00\x05hello",
                arbitrary_scheme="tezos_micheline",
            ),
            xtz_ctx,
            cfg,
        ),
        "ARB-05": (
            SigningRequest(
                kind="arbitrary_payload",
                chain_family="tezos",
                chain_id=xtz_ctx.chain_id,
                account=XTZ_TZ1_SOURCE,
                payload_bytes=b"\x03" + b"\x42" * 40,
                arbitrary_scheme="tezos_micheline",
            ),
            xtz_ctx,
            cfg,
        ),
        "ARB-06": (
            SigningRequest(
                kind="arbitrary_payload",
                chain_family="solana",
                chain_id="solana-mainnet",
                account=SOL_ACCOUNT,
                payload_bytes=b"\xffsolana offchain\x00\x00\x05\x00hello",
                arbitrary_scheme="solana_sign_message",
            ),
            sol_ctx,
            cfg,
        ),
        "ARB-07": (
            SigningRequest(
                kind="arbitrary_payload",
                chain_family="solana",
                chain_id="solana-mainnet",
                account=SOL_ACCOUNT,
                payload_bytes=b"\x80\x01\x00\x01\x02" + b"\x11" * 96,
                arbitrary_scheme="solana_sign_message",
            ),
            sol_ctx,
            cfg,
        ),
        "ARB-08": (
            SigningRequest(
                kind="arbitrary_payload",
                chain_family="tezos",
                chain_id=xtz_ctx.chain_id,
                account=XTZ_TZ1_SOURCE,
                payload_bytes=b"\x42" * 32 + b"\x72\x00" + b"\x17" * 52,
                arbitrary_scheme="tezos_micheline",
            ),
            xtz_ctx,
            cfg,
        ),
        "META-01": (
            replace(
                eth_xfer,
                name_resolution_reads=(
                    NameResolutionRead("ens-A", "alice.eth", EVM_UNKNOWN_SPENDER, "1"),
                    NameResolutionRead("ens-B", "alice.eth", EVM_UNKNOWN_SPENDER, "1"),
                ),
            ),
            eth_ctx,
            cfg,
        ),
        "META-02": (
            SigningRequest(
                kind="token_transfer",
                chain_family="evm",
                chain_id="1",
                account=EVM_ACCOUNT,
                payload_bytes=p_eth_xfer,
                recipient=EVM_RECIPIENT,
                value_units=100,
                asset=asset,
                token_block="block-1",
                token_reads=(
                    Read("node-A", asset, "block-1", "onchain", 6),
                    Read("node-B", asset, "block-1", "onchain", 18),
                ),
                simulations=_sims(eth_ctx, p_eth_xfer),
            ),
            eth_ctx,
            cfg,
        ),
        "BIND-01": (
            SigningRequest(
                kind="erc20_approve",
                chain_family="evm",
                chain_id="1",
                account=EVM_ACCOUNT,
                payload_bytes=p_bound,
                spender=EVM_CURATED_SPENDER,
                grant_amount=500,
                simulations=_sims(eth_ctx, p_bound),
            ),
            eth_ctx,
            cfg,
        ),
    }


class SigningPolicyConformanceTests(unittest.TestCase):
    def test_inventory_schema_and_case_uniqueness(self):
        inventory = json.loads(INVENTORY_PATH.read_text())
        self.assertEqual(inventory["policy_domain"], "kukai-signing-policy-v1")
        ids = [case["id"] for case in inventory["cases"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 59)
        chains = {case["chain"] for case in inventory["cases"]}
        self.assertEqual(chains, {"ethereum", "base", "solana", "tezos"})

    def test_inventory_cases_execute_and_match_expectations(self):
        inventory = json.loads(INVENTORY_PATH.read_text())
        cases_by_id = _build_inventory_cases()
        inventory_ids = [case["id"] for case in inventory["cases"]]
        self.assertEqual(set(cases_by_id.keys()), set(inventory_ids))

        for case in inventory["cases"]:
            case_id = case["id"]
            req, ctx, cfg = cases_by_id[case_id]
            dec = evaluate_request(req, ctx, cfg, now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
            with self.subTest(case_id=case_id):
                self.assertEqual(dec.verdict, case["expected_verdict"])
                if "expected_reason" in case:
                    self.assertEqual(dec.reason, case["expected_reason"])
                if "requires_ios" in case:
                    self.assertEqual(dec.requires_ios, case["requires_ios"])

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

        # GRANT-03: Allowed with warnings + iOS when per-dApp opt-in is enabled for this origin & chain.
        unlim_origin_a = replace(unlim, dapp_origin=DAPP_ORIGIN_A)
        opt_in_cfg = _default_config(
            unlimited_unknown_spender_opt_in_origins=frozenset({("1", DAPP_ORIGIN_A)})
        )
        dec3 = evaluate_request(
            unlim_origin_a,
            ctx,
            opt_in_cfg,
            now=NOW,
            reviewed_at=REVIEWED_AT,
            expires_at=EXPIRES_AT,
        )
        self.assertEqual(dec3.verdict, "allow_with_warnings")
        self.assertTrue(dec3.requires_ios)
        self.assertIn("unlimited_grant", dec3.warnings)
        self.assertIn("unknown_spender", dec3.warnings)
        self.assertEqual(dec3.display["dapp_origin"], DAPP_ORIGIN_A)

        # GRANT-12: Opt-in for origin A on Ethereum does NOT allow origin B or Base or missing origin.
        for bad_req, bad_ctx in (
            (replace(unlim, dapp_origin=DAPP_ORIGIN_B), ctx),
            (replace(unlim, dapp_origin=None), ctx),
            (
                replace(
                    unlim,
                    chain_id="8453",
                    dapp_origin=DAPP_ORIGIN_A,
                    simulations=_sims(_evm_ctx("8453"), payload),
                ),
                _evm_ctx("8453"),
            ),
        ):
            dec_other = evaluate_request(
                bad_req, bad_ctx, opt_in_cfg, now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT
            )
            self.assertEqual(dec_other.verdict, "refuse")
            self.assertEqual(dec_other.reason, "unlimited_grant_unknown_spender")

        # GRANT-11: Plain erc20_approve with missing/undecoded grant_amount fails closed.
        missing_amt = replace(bounded, grant_amount=None)
        dec_missing_amt = evaluate_request(
            missing_amt, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT
        )
        self.assertEqual(dec_missing_amt.verdict, "refuse")
        self.assertEqual(dec_missing_amt.reason, "missing_grant_amount")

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
                "details": [{"token": EVM_RECIPIENT, "amount": PERMIT2_ALLOWANCE_UNLIMITED, "expiration": NOW + 3600}],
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

        # GRANT-08: Permit2 PermitTransferFrom with canonical `permitted` dict refuses unlimited unknown spender
        # and displays bounded amount when curated.
        permit2_xfer_unlim = SigningRequest(
            kind="eip712_permit",
            chain_family="evm",
            chain_id="8453",
            account=EVM_ACCOUNT,
            payload_bytes=b"permit2-transfer-from",
            eip712_domain={"name": "Permit2", "chainId": 8453, "verifyingContract": EVM_RECIPIENT},
            eip712_primary_type="PermitTransferFrom",
            eip712_message={
                "permitted": {"token": EVM_RECIPIENT, "amount": UINT256_MAX},
                "spender": EVM_UNKNOWN_SPENDER,
                "nonce": 1,
                "deadline": NOW + 3600,
            },
        )
        dec8 = evaluate_request(permit2_xfer_unlim, base_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec8.verdict, "refuse")
        self.assertEqual(dec8.reason, "unlimited_grant_unknown_spender")

        permit2_xfer_bounded = replace(
            permit2_xfer_unlim,
            eip712_message={
                "permitted": {"token": EVM_RECIPIENT, "amount": 42_000},
                "spender": EVM_CURATED_SPENDER,
                "nonce": 2,
                "deadline": NOW + 3600,
            },
        )
        dec8_ok = evaluate_request(permit2_xfer_bounded, base_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec8_ok.verdict, "allow")
        self.assertEqual(dec8_ok.display["grant_amount"], "42000")

        # PermitTransferFrom with missing amount in `permitted` fails closed.
        permit2_xfer_missing = replace(
            permit2_xfer_unlim,
            eip712_message={
                "permitted": {"token": EVM_RECIPIENT},
                "spender": EVM_CURATED_SPENDER,
                "nonce": 3,
                "deadline": NOW + 3600,
            },
        )
        dec8_miss = evaluate_request(permit2_xfer_missing, base_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec8_miss.verdict, "refuse")
        self.assertEqual(dec8_miss.reason, "missing_grant_amount")

        # GRANT-09: Permit2 PermitBatchTransferFrom with canonical `permitted` list refuses unlimited unknown spender.
        permit2_batch_xfer = SigningRequest(
            kind="eip712_permit",
            chain_family="evm",
            chain_id="8453",
            account=EVM_ACCOUNT,
            payload_bytes=b"permit2-batch-transfer-from",
            eip712_domain={"name": "Permit2", "chainId": 8453, "verifyingContract": EVM_RECIPIENT},
            eip712_primary_type="PermitBatchTransferFrom",
            eip712_message={
                "permitted": [
                    {"token": EVM_RECIPIENT, "amount": 100},
                    {"token": EVM_CURATED_SPENDER, "amount": UINT256_MAX},
                ],
                "spender": EVM_UNKNOWN_SPENDER,
                "nonce": 4,
                "deadline": NOW + 3600,
            },
        )
        dec9 = evaluate_request(permit2_batch_xfer, base_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec9.verdict, "refuse")
        self.assertEqual(dec9.reason, "unlimited_grant_unknown_spender")

        # GRANT-10: Renamed primaryType carrying Permit2 `permitted` still promotes to grant and refuses.
        renamed_permit2 = SigningRequest(
            kind="eip712_typed_message",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=b"renamed-permit2-permitted",
            eip712_domain={"name": "CustomRouter", "chainId": 1, "verifyingContract": EVM_RECIPIENT},
            eip712_primary_type="SwapIntent",
            eip712_message={
                "permitted": {"token": EVM_RECIPIENT, "amount": UINT256_MAX},
                "spender": EVM_UNKNOWN_SPENDER,
                "nonce": 5,
                "deadline": NOW + 3600,
            },
        )
        self.assertEqual(classify_request(renamed_permit2), "grant")
        dec10 = evaluate_request(renamed_permit2, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec10.verdict, "refuse")
        self.assertEqual(dec10.reason, "unlimited_grant_unknown_spender")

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
        payload = SOL_TRANSFER_TX_BYTES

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
            payload_bytes=SOL_SPL_APPROVE_TX_BYTES,
            spender=SOL_CURATED_SPENDER,
            grant_amount=1_000,
            simulations=_sims(ctx, SOL_SPL_APPROVE_TX_BYTES),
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
            payload_bytes=SOL_SPL_SET_AUTH_TX_BYTES,
            spender=SOL_UNKNOWN_SPENDER,
            simulations=_sims(ctx, SOL_SPL_SET_AUTH_TX_BYTES),
        )
        dec6 = evaluate_request(spl_auth, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec6.verdict, "refuse")
        self.assertEqual(dec6.reason, "unlimited_grant_unknown_spender")

        # SOL-07: Base58 string that does not decode to 32 bytes is refused.
        bad_sol_dest = replace(ordinary, recipient=SOL_INVALID_SHORT)
        dec7 = evaluate_request(bad_sol_dest, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec7.verdict, "refuse")
        self.assertEqual(dec7.reason, "invalid_recipient_address")

    def test_tezos_protocol_gating_and_original_bytes_binding(self):
        ctx = _xtz_ctx(XTZ_TZ1_SOURCE)
        payload = XTZ_TX_TZ5_BYTES

        # XTZ-01: tz1 -> tz5 refused when tz5_account_enable is False.
        req_tz5 = SigningRequest(
            kind="native_transfer",
            chain_family="tezos",
            chain_id=ctx.chain_id,
            account=XTZ_TZ1_SOURCE,
            payload_bytes=payload,
            recipient=XTZ_TZ5_DEST,
            value_units=int(TEZOS_SYNTHETIC["transaction"]["amount"]),
            tezos_protocol_reads=_xtz_proto(ctx, tz5_enable=False),
            simulations=_sims(ctx, payload),
        )
        dec1 = evaluate_request(req_tz5, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec1.verdict, "refuse")
        self.assertEqual(dec1.reason, "tz5_disabled_by_protocol")

        # XTZ-02: tz1 -> tz5 allowed when tz5_account_enable is True (1,000,000 mutez > web_native_limit_units -> iOS).
        req_tz5_ok = replace(req_tz5, tezos_protocol_reads=_xtz_proto(ctx, tz5_enable=True))
        dec2 = evaluate_request(req_tz5_ok, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec2.verdict, "allow")
        self.assertTrue(dec2.requires_ios)

        # XTZ-03 & XTZ-04: tz4 reveal requires non-zero 96-byte proof field offline while cryptographic
        # BLS12-381 verification runs in the agreed two-provider U025 node simulation.
        tz4_ctx = _xtz_ctx(XTZ_TZ4_SOURCE)
        reveal_missing = SigningRequest(
            kind="tezos_reveal",
            chain_family="tezos",
            chain_id=tz4_ctx.chain_id,
            account=XTZ_TZ4_SOURCE,
            payload_bytes=XTZ_REVEAL_TZ4_BYTES,
            tezos_operation_kind="reveal",
            tezos_tz4_proof=b"\x00" * 96,
            tezos_protocol_reads=_xtz_proto(tz4_ctx, admitted=("tz1", "tz4")),
            simulations=_sims(tz4_ctx, XTZ_REVEAL_TZ4_BYTES),
        )
        dec3 = evaluate_request(reveal_missing, tz4_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec3.verdict, "refuse")
        self.assertEqual(dec3.reason, "missing_or_invalid_tz4_proof")

        reveal_ok = replace(reveal_missing, tezos_tz4_proof=b"\xab" * 96)
        dec4 = evaluate_request(reveal_ok, tz4_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec4.verdict, "allow")
        self.assertEqual(dec4.display["tz4_proof_verification"], "structural_96b_and_node_simulation")

        # XTZ-05: Unadmitted tz5 owned source refused (DEC-027).
        tz5_ctx = _xtz_ctx(XTZ_TZ5_SOURCE)
        tz5_src_req = SigningRequest(
            kind="native_transfer",
            chain_family="tezos",
            chain_id=tz5_ctx.chain_id,
            account=XTZ_TZ5_SOURCE,
            payload_bytes=XTZ_TX_TZ1_BYTES,
            recipient=XTZ_TZ1_DEST,
            value_units=10,
            tezos_protocol_reads=_xtz_proto(tz5_ctx, tz5_enable=True, admitted=("tz1",)),
            simulations=_sims(tz5_ctx, XTZ_TX_TZ1_BYTES),
        )
        dec5 = evaluate_request(tz5_src_req, tz5_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec5.verdict, "refuse")
        self.assertEqual(dec5.reason, "unadmitted_tezos_source_type")

        # XTZ-08: Admitted tz5 source is still gated by tz5_account_enable (U025 validate.ml).
        tz5_src_disabled = replace(
            tz5_src_req, tezos_protocol_reads=_xtz_proto(tz5_ctx, tz5_enable=False, admitted=("tz1", "tz5"))
        )
        dec8_src = evaluate_request(tz5_src_disabled, tz5_ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec8_src.verdict, "refuse")
        self.assertEqual(dec8_src.reason, "tz5_disabled_by_protocol")

        # XTZ-09: tz4 delegation gated by allow_tz4_delegate_enable.
        delegation_bytes = bytes.fromhex("42" * 32) + b"\x6e\x00" + b"\x17" * 20 + b"\xf4\x03\x01\xdc\x0b\x00\xff\x03" + b"\x44" * 20
        tz4_del_req = SigningRequest(
            kind="tezos_delegation",
            chain_family="tezos",
            chain_id=ctx.chain_id,
            account=XTZ_TZ1_SOURCE,
            payload_bytes=delegation_bytes,
            spender=XTZ_TZ4_SOURCE,
            tezos_operation_kind="delegation",
            tezos_protocol_reads=_xtz_proto(ctx, allow_tz4_delegate=False),
            simulations=_sims(ctx, delegation_bytes),
        )
        dec9_del = evaluate_request(tz4_del_req, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec9_del.verdict, "refuse")
        self.assertEqual(dec9_del.reason, "tz4_delegate_disabled_by_protocol")

        tz4_del_ok = replace(tz4_del_req, tezos_protocol_reads=_xtz_proto(ctx, allow_tz4_delegate=True))
        dec9_del_ok = evaluate_request(tz4_del_ok, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec9_del_ok.verdict, "allow_with_warnings")
        self.assertTrue(dec9_del_ok.requires_ios)

        # XTZ-10: Delegation to tz5 is ALWAYS refused even when tz5_account_enable is True.
        tz5_del_req = SigningRequest(
            kind="tezos_delegation",
            chain_family="tezos",
            chain_id=ctx.chain_id,
            account=XTZ_TZ1_SOURCE,
            payload_bytes=delegation_bytes,
            spender=XTZ_TZ5_DEST,
            tezos_operation_kind="delegation",
            tezos_protocol_reads=_xtz_proto(ctx, tz5_enable=True),
            simulations=_sims(ctx, delegation_bytes),
        )
        dec10_del = evaluate_request(tz5_del_req, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec10_del.verdict, "refuse")
        self.assertEqual(dec10_del.reason, "tz5_delegate_not_allowed")

        # XTZ-11: Non-BLS reveal (tz1) carrying a 96-byte proof is refused.
        tz1_reveal_with_proof = SigningRequest(
            kind="tezos_reveal",
            chain_family="tezos",
            chain_id=ctx.chain_id,
            account=XTZ_TZ1_SOURCE,
            payload_bytes=XTZ_REVEAL_TZ1_BYTES,
            tezos_operation_kind="reveal",
            tezos_tz4_proof=b"\xab" * 96,
            tezos_protocol_reads=_xtz_proto(ctx),
            simulations=_sims(ctx, XTZ_REVEAL_TZ1_BYTES),
        )
        dec11_rev = evaluate_request(tz1_reveal_with_proof, ctx, _default_config(), now=NOW, reviewed_at=REVIEWED_AT, expires_at=EXPIRES_AT)
        self.assertEqual(dec11_rev.verdict, "refuse")
        self.assertEqual(dec11_rev.reason, "unexpected_reveal_proof_for_non_bls")

        # XTZ-12: Invalid Base58Check checksum on Tezos address is refused.
        bad_ctx = _xtz_ctx(XTZ_TZ4_BAD_CHECKSUM)
        dec12_bad = evaluate_request(
            replace(reveal_ok, account=XTZ_TZ4_BAD_CHECKSUM),
            bad_ctx,
            _default_config(),
            now=NOW,
            reviewed_at=REVIEWED_AT,
            expires_at=EXPIRES_AT,
        )
        self.assertEqual(dec12_bad.verdict, "refuse")
        self.assertEqual(dec12_bad.reason, "invalid_active_account")

        # XTZ-06: FA2 update_operators to unknown spender refused.
        fa2_req = SigningRequest(
            kind="fa2_update_operators",
            chain_family="tezos",
            chain_id=ctx.chain_id,
            account=XTZ_TZ1_SOURCE,
            payload_bytes=XTZ_TX_TZ1_BYTES,
            spender=XTZ_KT1_SPENDER,
            tezos_protocol_reads=_xtz_proto(ctx),
            simulations=_sims(ctx, XTZ_TX_TZ1_BYTES),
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

        # Explicit default Unit parameter (ff0000000002030b) vs omitted canonical bytes (00)
        # produce distinct approval digests (matches tests/check-tezos-encoding.cjs:134).
        req_unit = replace(
            req_tz5_ok,
            payload_bytes=XTZ_TX_TZ5_EXPLICIT_UNIT_BYTES,
            simulations=_sims(ctx, XTZ_TX_TZ5_EXPLICIT_UNIT_BYTES),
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

        # Raw unsigned Tezos manager operations (0x6c transfer, 0x72 update_consensus_key, 0x73 update_companion_key) are refused.
        for op_tag in (b"\x6c", b"\x72", b"\x73"):
            dec_xtz_raw = evaluate_request(
                SigningRequest(
                    kind="arbitrary_payload",
                    chain_family="evm",
                    chain_id="1",
                    account=EVM_ACCOUNT,
                    payload_bytes=b"\x42" * 32 + op_tag + b"\x00" + b"\x17" * 52,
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
        self.assertEqual(dec4.verdict, "allow_with_warnings")
        self.assertTrue(dec4.requires_ios)
        self.assertIn("undecoded_micheline", dec4.warnings)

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
                    hashlib.sha3_256(
                        json.dumps(
                            {"kind": "erc20_approve", "warnings": [], "display": dec.display},
                            sort_keys=True,
                            separators=(",", ":"),
                        ).encode()
                    ).digest(),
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


class SigningPolicyBypassRegressionTest(unittest.TestCase):
    """Requests that previously received an approval with a missing or misleading review."""

    def _evaluate(self, request: SigningRequest, config: PolicyConfig | None = None):
        return evaluate_request(
            request,
            _evm_ctx(),
            config or _default_config(),
            now=NOW,
            reviewed_at=REVIEWED_AT,
            expires_at=EXPIRES_AT,
        )

    def _typed(self, primary_type: str, message: dict[str, object]) -> SigningRequest:
        return SigningRequest(
            kind="eip712_typed_message",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=b"\x19\x01" + b"\x11" * 64,
            eip712_domain={"name": "Token", "chainId": 1, "verifyingContract": EVM_RECIPIENT},
            eip712_primary_type=primary_type,
            eip712_message=message,
        )

    def test_approval_binds_the_reviewed_recipient_and_amount(self) -> None:
        payload = b"\x02" + b"\x01" * 64
        request = SigningRequest(
            kind="native_transfer",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=payload,
            recipient=EVM_RECIPIENT,
            value_units=10,
            simulations=_sims(_evm_ctx(), payload),
        )
        approval = self._evaluate(request).approval
        assert approval is not None
        for changed in (replace(request, recipient=EVM_UNKNOWN_SPENDER), replace(request, value_units=11)):
            self.assertEqual(
                verify_approval(approval, changed, _evm_ctx(), _default_config(), now=NOW + 1),
                (False, "approval_binding_mismatch"),
            )

    def test_permit2_uint160_max_is_unlimited(self) -> None:
        details = {"token": EVM_RECIPIENT, "amount": PERMIT2_ALLOWANCE_UNLIMITED, "expiration": NOW + 100, "nonce": 0}
        decision = self._evaluate(
            self._typed("PermitSingle", {"details": details, "spender": EVM_UNKNOWN_SPENDER, "sigDeadline": NOW + 100})
        )
        self.assertEqual((decision.verdict, decision.reason), ("refuse", "unlimited_grant_unknown_spender"))

    def test_allowed_false_does_not_turn_a_valued_permit_into_a_revocation(self) -> None:
        message = {"spender": EVM_UNKNOWN_SPENDER, "value": UINT256_MAX, "nonce": 0, "deadline": NOW + 100, "allowed": False}
        decision = self._evaluate(self._typed("Permit", message))
        self.assertEqual((decision.verdict, decision.reason), ("refuse", "contradictory_grant_fields"))

    def test_simulated_authority_effect_requires_ios(self) -> None:
        payload = b"\xde\xad\xbe\xef"
        one, two = _sims(_evm_ctx(), payload)
        sims = (
            replace(one, detected_token_or_authority_effect=True),
            replace(two, detected_token_or_authority_effect=True),
        )
        for kind in ("unknown_contract_call", "native_transfer"):
            with self.subTest(kind=kind):
                decision = self._evaluate(
                    SigningRequest(
                        kind=kind,  # type: ignore[arg-type]
                        chain_family="evm",
                        chain_id="1",
                        account=EVM_ACCOUNT,
                        payload_bytes=payload,
                        recipient=EVM_RECIPIENT,
                        value_units=1,
                        simulations=sims,
                    )
                )
                self.assertTrue(decision.requires_ios)
                self.assertIn("token_or_authority_effect", decision.warnings)

    def test_eip7702_authorization_keeps_the_simulated_effect_warning(self) -> None:
        payload = b"\x04" + b"\x11" * 80
        one, two = _sims(_evm_ctx(), payload)
        for kind in ("eip7702_authorization", "native_transfer"):
            with self.subTest(kind=kind):
                decision = self._evaluate(
                    SigningRequest(
                        kind=kind,  # type: ignore[arg-type]
                        chain_family="evm",
                        chain_id="1",
                        account=EVM_ACCOUNT,
                        payload_bytes=payload,
                        recipient=EVM_RECIPIENT,
                        simulations=(
                            replace(one, detected_token_or_authority_effect=True),
                            replace(two, detected_token_or_authority_effect=True),
                        ),
                        eip7702_authorizations=((1, "0x5555555555555555555555555555555555555555"),),
                    )
                )
                self.assertEqual(
                    (decision.verdict, decision.category),
                    ("allow_with_warnings", "eip7702_authorization"),
                )
                self.assertIn("token_or_authority_effect", decision.warnings)

    def test_spender_checksum_case_is_not_a_contradiction(self) -> None:
        spender = "0xAbCdEf0123456789abcdef0123456789ABCDEF01"
        message = {"owner": EVM_ACCOUNT, "spender": spender.lower(), "value": 5, "nonce": 0, "deadline": NOW + 100}
        decision = self._evaluate(replace(self._typed("Permit", message), spender=spender))
        self.assertEqual((decision.verdict, decision.reason), ("allow_with_warnings", "ok"))

    def test_message_that_cannot_be_bound_is_refused(self) -> None:
        for message in ({"contents": b"\x01"}, {"a": 1, 2: 3}):
            with self.subTest(message=message):
                decision = self._evaluate(self._typed("Mail", message))  # type: ignore[arg-type]
                self.assertEqual((decision.verdict, decision.reason), ("refuse", "invalid_eip712_message"))

    def test_deeply_nested_eip712_message_is_refused_without_recursion_error(self) -> None:
        nested: dict[str, object] = {"leaf": "ok"}
        for _ in range(2_000):
            nested = {"inner": nested}
        decision = self._evaluate(self._typed("Mail", nested))
        self.assertEqual((decision.verdict, decision.reason), ("refuse", "invalid_eip712_message"))

    def _unlimited_approve(self) -> SigningRequest:
        payload = b"\x02" + b"\x11" * 80
        return SigningRequest(
            kind="erc20_approve",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=payload,
            spender=EVM_UNKNOWN_SPENDER,
            grant_amount=UINT256_MAX,
            simulations=_sims(_evm_ctx(), payload),
        )

    def test_extra_fields_do_not_lift_a_grant_refusal(self) -> None:
        approve = self._unlimited_approve()
        delegate = "0x5555555555555555555555555555555555555555"
        self.assertIn(("1", delegate), _default_config().curated_eip7702_delegates)
        for reason, request in (
            ("unlimited_grant_unknown_spender", approve),
            ("eip7702_combined_request_unsupported", replace(approve, eip7702_authorizations=((1, delegate),))),
            ("unexpected_eip712_fields", replace(approve, eip712_message={"allowed": False})),
        ):
            with self.subTest(reason=reason):
                decision = self._evaluate(request)
                self.assertEqual((decision.verdict, decision.reason), ("refuse", reason))

    def test_declared_revocation_must_grant_nothing(self) -> None:
        for value, expected in ((0, "allow"), (5, "refuse"), (UINT256_MAX, "refuse")):
            with self.subTest(value=value):
                message = {
                    "owner": EVM_ACCOUNT,
                    "spender": EVM_UNKNOWN_SPENDER,
                    "value": value,
                    "nonce": 0,
                    "deadline": NOW + 100,
                }
                decision = self._evaluate(replace(self._typed("Permit", message), grant_revocation=True))
                self.assertEqual(decision.verdict, expected)

    def test_permit_inside_nested_arrays_is_not_an_ordinary_message(self) -> None:
        permit = {"owner": EVM_ACCOUNT, "spender": EVM_UNKNOWN_SPENDER, "value": 5, "nonce": 0, "deadline": NOW + 100}
        messages: list[dict[str, object]] = [{"a": [permit]}, {"a": [[permit]]}, {"a": [{"b": [[permit]]}]}]
        for message in messages:
            with self.subTest(message=message):
                decision = self._evaluate(self._typed("Order", message))
                self.assertEqual((decision.verdict, decision.reason), ("refuse", "invalid_grant_spender"))

    def test_malformed_typed_data_is_refused_without_an_exception(self) -> None:
        loop: list[object] = []
        loop.append(loop)
        decision = self._evaluate(self._typed("Mail", {"a": loop}))
        self.assertEqual((decision.verdict, decision.reason), ("refuse", "invalid_eip712_message"))
        request = self._typed("Mail", {"contents": "hi"})
        decision = self._evaluate(replace(request, eip712_domain={**(request.eip712_domain or {}), "name": b"T"}))
        self.assertEqual((decision.verdict, decision.reason), ("refuse", "invalid_eip712_domain"))

    def test_transfer_authorization_is_not_an_ordinary_message(self) -> None:
        message = {
            "from": EVM_ACCOUNT,
            "to": EVM_UNKNOWN_SPENDER,
            "value": 10**12,
            "validAfter": 0,
            "validBefore": NOW + 100,
            "nonce": "0x01",
        }
        self.assertEqual(self._evaluate(self._typed("TransferWithAuthorization", message)).verdict, "refuse")

    def test_hidden_zero_width_and_alm_characters_refused(self) -> None:
        for ch in ("\u200b", "\u061c", "\u2060", "\ufeff"):
            with self.subTest(ch=repr(ch)):
                personal = SigningRequest(
                    kind="arbitrary_payload",
                    chain_family="evm",
                    chain_id="1",
                    account=EVM_ACCOUNT,
                    payload_bytes=f"Approve{ch} transfer".encode(),
                    arbitrary_scheme="evm_personal_sign",
                )
                dec = self._evaluate(personal)
                self.assertEqual((dec.verdict, dec.reason), ("refuse", "malicious_metadata"))

                meta = SigningRequest(
                    kind="arbitrary_payload",
                    chain_family="evm",
                    chain_id="1",
                    account=EVM_ACCOUNT,
                    payload_bytes=b"Hello Kukai",
                    arbitrary_scheme="evm_personal_sign",
                    metadata_labels=(f"label{ch}text",),
                )
                dec_meta = self._evaluate(meta)
                self.assertEqual((dec_meta.verdict, dec_meta.reason), ("refuse", "malicious_metadata"))

    def test_32_byte_readable_utf8_message_allowed_while_binary_hash_refused(self) -> None:
        readable_32 = b"Sign in to Kukai on mainnet now!"
        self.assertEqual(len(readable_32), 32)
        dec_ok = self._evaluate(
            SigningRequest(
                kind="arbitrary_payload",
                chain_family="evm",
                chain_id="1",
                account=EVM_ACCOUNT,
                payload_bytes=readable_32,
                arbitrary_scheme="evm_personal_sign",
            )
        )
        self.assertEqual(dec_ok.verdict, "allow")

        for raw_hash in (b"\xab" * 32, bytes(range(32))):
            dec_bad = self._evaluate(
                SigningRequest(
                    kind="arbitrary_payload",
                    chain_family="evm",
                    chain_id="1",
                    account=EVM_ACCOUNT,
                    payload_bytes=raw_hash,
                    arbitrary_scheme="evm_personal_sign",
                )
            )
            self.assertEqual((dec_bad.verdict, dec_bad.reason), ("refuse", "raw_hash_refused"))

    def test_mutant_killing_boundaries_and_display_exactness(self) -> None:
        # 1. Unlimited threshold boundary: 2**255 is unlimited, 2**255 - 1 is bounded.
        payload = b"\x02" + b"\x99" * 64
        base_approve = SigningRequest(
            kind="erc20_approve",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=payload,
            spender=EVM_UNKNOWN_SPENDER,
            grant_amount=EVM_UNLIMITED_THRESHOLD,
            simulations=_sims(_evm_ctx(), payload),
        )
        dec_at = self._evaluate(base_approve)
        self.assertEqual((dec_at.verdict, dec_at.reason), ("refuse", "unlimited_grant_unknown_spender"))
        dec_below = self._evaluate(replace(base_approve, grant_amount=EVM_UNLIMITED_THRESHOLD - 1))
        self.assertEqual(dec_below.verdict, "allow_with_warnings")
        self.assertFalse(dec_below.display["unlimited"])

        # 2. Approval lifetime cap: 120s allowed, 121s refused.
        xfer = SigningRequest(
            kind="native_transfer",
            chain_family="evm",
            chain_id="1",
            account=EVM_ACCOUNT,
            payload_bytes=payload,
            recipient=EVM_RECIPIENT,
            value_units=10,
            simulations=_sims(_evm_ctx(), payload),
        )
        dec_cap_ok = evaluate_request(
            xfer,
            _evm_ctx(),
            _default_config(),
            now=NOW,
            reviewed_at=REVIEWED_AT,
            expires_at=REVIEWED_AT + MAX_APPROVAL_LIFETIME_SECS,
        )
        self.assertEqual(dec_cap_ok.verdict, "allow")
        dec_cap_over = evaluate_request(
            xfer,
            _evm_ctx(),
            _default_config(),
            now=NOW,
            reviewed_at=REVIEWED_AT,
            expires_at=REVIEWED_AT + MAX_APPROVAL_LIFETIME_SECS + 1,
        )
        self.assertEqual((dec_cap_over.verdict, dec_cap_over.reason), ("refuse", "invalid_approval_lifetime"))

        # 3. Account mismatch check.
        dec_acct = self._evaluate(replace(xfer, account=EVM_UNKNOWN_SPENDER))
        self.assertEqual((dec_acct.verdict, dec_acct.reason), ("refuse", "account_mismatch"))

        # 4. Displayed recipient and amount exactness across distinct inputs.
        dec_a = self._evaluate(xfer)
        dec_b = self._evaluate(replace(xfer, recipient=EVM_CURATED_SPENDER, value_units=42))
        self.assertEqual(dec_a.display["recipient"], EVM_RECIPIENT)
        self.assertEqual(dec_a.display["value_units"], "10")
        self.assertEqual(dec_b.display["recipient"], EVM_CURATED_SPENDER)
        self.assertEqual(dec_b.display["value_units"], "42")


if __name__ == "__main__":
    unittest.main()
