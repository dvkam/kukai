"""Empirical signing policy and transaction conformance engine for issue #19 (P2-08).

Covers policy precedence, canonical approval binding, refusal rules, Tezos protocol
capability gating, Solana durable-nonce and SPL approvals, EVM network ambiguity,
EIP-712 typed data, ERC-20/NFT approvals and permits, EIP-7702 authorizations,
stale-simulation and provider-disagreement refusals, and iOS confirmation requirements.

No RPC or network calls are performed; callers supply exact payload bytes and
independent provider observations.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import struct
from dataclasses import dataclass, field
from typing import Any, Literal

from experiments.token_amounts.policy import Asset, Read, token_amount

ChainFamily = Literal["evm", "solana", "tezos"]
RequestKind = Literal[
    "native_transfer",
    "token_transfer",
    "erc20_approve",
    "nft_approval",
    "eip712_permit",
    "spl_approve",
    "spl_set_authority",
    "fa2_update_operators",
    "tezos_delegation",
    "eip7702_authorization",
    "eip712_typed_message",
    "unknown_contract_call",
    "arbitrary_payload",
    "tezos_reveal",
]
PolicyCategory = Literal[
    "eip7702_authorization",
    "grant",
    "typed_message",
    "transfer",
    "unknown_contract_call",
    "arbitrary_payload",
]
DecisionVerdict = Literal["allow", "allow_with_warnings", "refuse"]
SimulationStatus = Literal["success", "failed", "unavailable"]

DOMAIN_SEPARATOR = b"kukai-signing-policy-v1\x00"
IOS_CONFIRM_DOMAIN = b"kukai-ios-confirm-v1\x00"
MAX_APPROVAL_LIFETIME_SECS = 120
DEFAULT_MAX_SIMULATION_AGE_SECS = 30
UINT256_MAX = (1 << 256) - 1
EVM_UNLIMITED_THRESHOLD = 1 << 255
# Decoded facts that carry the most a transaction can cost on top of the value it moves. Solana has none:
# its base fee is 5000 lamports per signature, and the decoder refuses a transfer with a priority fee.
NETWORK_COST_FACTS = ("max_fee_wei", "max_cost_mutez")
PERMIT2_ALLOWANCE_UNLIMITED = (1 << 160) - 1  # Permit2 AllowanceTransfer uint160 sentinel
SPL_U64_MAX = (1 << 64) - 1
ZERO_EVM_ADDRESS = "0x" + "00" * 20

EVM_CHAIN_NAMES: dict[str, str] = {
    "1": "Ethereum",
    "8453": "Base",
}

# Explicit policy precedence order (highest severity / most restrictive first).
POLICY_PRECEDENCE: tuple[PolicyCategory, ...] = (
    "eip7702_authorization",
    "grant",
    "typed_message",
    "transfer",
    "unknown_contract_call",
    "arbitrary_payload",
)

GRANT_KINDS: frozenset[str] = frozenset(
    {
        "erc20_approve",
        "nft_approval",
        "eip712_permit",
        "spl_approve",
        "spl_set_authority",
        "fa2_update_operators",
        "tezos_delegation",
    }
)

PERMIT_PRIMARY_TYPES: frozenset[str] = frozenset(
    {
        "Permit",
        "PermitSingle",
        "PermitBatch",
        "PermitTransferFrom",
        "PermitWitnessTransferFrom",
        "PermitBatchTransferFrom",
        "PermitBatchWitnessTransferFrom",
        "PermitForAll",
    }
)

_AUTHORITY_SHAPES: tuple[frozenset[str], ...] = (
    frozenset({"from", "to", "value", "validafter", "validbefore"}),
    frozenset({"operator", "approved"}),
    frozenset({"offerer", "offer", "consideration"}),
    frozenset({"to", "value", "data", "operation"}),
)

_BIDI_AND_CONTROL_RE = re.compile(
    r"[\x00-\x1f\x7f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]"
)
_TEXT_FORBIDDEN_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]"
)
_EVM_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_HEX_HASH_32_RE = re.compile(r"^(?:0x)?[0-9a-fA-F]{64}$")
_BASE58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_BASE58_MAP: dict[str, int] = {ch: idx for idx, ch in enumerate(_BASE58_ALPHABET)}
_TEZOS_ADDRESS_PREFIXES: dict[str, bytes] = {
    "tz1": b"\x06\xa1\x9f",
    "tz2": b"\x06\xa1\xa1",
    "tz3": b"\x06\xa1\xa4",
    "tz4": b"\x06\xa1\xa6",
    "tz5": b"\x06\xa1\xa9",
    "KT1": b"\x02\x5a\x79",
}
_SOLANA_OFFCHAIN_PREFIX = b"\xffsolana offchain"


def _is_uint(value: object, max_value: int) -> bool:
    return type(value) is int and 0 <= value <= max_value


def _has_malicious_metadata(text: str) -> bool:
    return bool(_BIDI_AND_CONTROL_RE.search(text))


def _b58decode(text: str) -> bytes | None:
    if not isinstance(text, str) or not text:
        return None
    num = 0
    for ch in text:
        digit = _BASE58_MAP.get(ch)
        if digit is None:
            return None
        num = num * 58 + digit
    leading_zeros = len(text) - len(text.lstrip("1"))
    raw = num.to_bytes((num.bit_length() + 7) // 8, "big") if num else b""
    return b"\x00" * leading_zeros + raw


def _b58check_decode(text: str) -> bytes | None:
    raw = _b58decode(text)
    if raw is None or len(raw) < 5:
        return None
    payload, checksum = raw[:-4], raw[-4:]
    expected = hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    if not hmac.compare_digest(checksum, expected):
        return None
    return payload


def _is_valid_evm_address(addr: str) -> bool:
    return isinstance(addr, str) and bool(_EVM_ADDR_RE.fullmatch(addr))


def _is_valid_tezos_address(addr: str) -> bool:
    if not isinstance(addr, str) or len(addr) != 36:
        return False
    expected_prefix = _TEZOS_ADDRESS_PREFIXES.get(addr[:3])
    if expected_prefix is None:
        return False
    decoded = _b58check_decode(addr)
    return decoded is not None and len(decoded) == 23 and decoded[:3] == expected_prefix


def _is_valid_solana_address(addr: str) -> bool:
    if not isinstance(addr, str) or not (32 <= len(addr) <= 44):
        return False
    decoded = _b58decode(addr)
    return decoded is not None and len(decoded) == 32


def _validate_address_for_family(family: ChainFamily, addr: str) -> bool:
    if family == "evm":
        return _is_valid_evm_address(addr)
    if family == "tezos":
        return _is_valid_tezos_address(addr)
    if family == "solana":
        return _is_valid_solana_address(addr)
    return False


def _looks_like_supported_chain_transaction(payload: bytes) -> str | None:
    """Detect bytes that parse as a transaction envelope on any supported chain."""
    if not payload:
        return None
    # EVM EIP-2718 typed transaction envelopes (0x01..0x04 followed by RLP list prefix).
    if len(payload) >= 10 and payload[0] in (0x01, 0x02, 0x03, 0x04) and payload[1] >= 0xC0:
        return "evm_typed_tx"
    # EVM legacy RLP transaction envelope (RLP list with plausible encoded length).
    if len(payload) >= 10 and payload[0] >= 0xF8:
        len_of_len = payload[0] - 0xF7
        if 1 <= len_of_len <= 4 and len(payload) >= 1 + len_of_len:
            declared = int.from_bytes(payload[1 : 1 + len_of_len], "big")
            if declared == len(payload) - 1 - len_of_len:
                return "evm_legacy_rlp_tx"
    # Tezos generic operation watermark (0x03) or block/endorsement (0x01/0x02).
    if len(payload) >= 34 and payload[0] == 0x03:
        return "tezos_watermarked_op"
    # Tezos raw unsigned manager operation (32-byte branch + manager op tag 107..112, 114, 115 + implicit source curve tag 0x00..0x04).
    if (
        len(payload) >= 60
        and payload[32] in (0x6B, 0x6C, 0x6D, 0x6E, 0x6F, 0x70, 0x72, 0x73)
        and payload[33] in (0x00, 0x01, 0x02, 0x03, 0x04)
    ):
        return "tezos_unsigned_op"
    # Solana versioned v0 transaction message (0x80 + 3-byte header + compact account count).
    if len(payload) >= 68 and payload[0] == 0x80:
        num_req, num_ro_signed, _num_ro_unsigned = payload[1], payload[2], payload[3]
        if 1 <= num_req <= 16 and num_ro_signed <= num_req and 1 <= payload[4] <= 64:
            return "solana_v0_tx"
    # Solana legacy transaction message (3-byte header + compact account count + 32-byte keys + 32-byte blockhash).
    if len(payload) >= 68 and 1 <= payload[0] <= 16 and payload[1] <= payload[0]:
        acct_count = payload[3]
        if 1 <= acct_count <= 32 and len(payload) >= 4 + acct_count * 32 + 32:
            # Exclude printable ASCII/UTF-8 text that coincidentally starts with control bytes (already < 0x20).
            return "solana_legacy_tx"
    return None


def _is_raw_hash_payload(payload: bytes) -> bool:
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        return len(payload) == 32
    if _HEX_HASH_32_RE.fullmatch(text.strip()):
        return True
    if len(payload) == 32:
        return not all(ch.isprintable() or ch in "\t\n\r" for ch in text)
    return False


_MAX_EIP712_DEPTH = 32
_MAX_EIP712_NODES = 10_000


def _exceeds_max_depth(obj: Any, max_depth: int = _MAX_EIP712_DEPTH) -> bool:
    """True when nesting is deeper than max_depth or the walk visits more than _MAX_EIP712_NODES containers."""
    stack: list[tuple[Any, int]] = [(obj, 0)]
    visited = 0
    while stack:
        cur, depth = stack.pop()
        visited += 1
        if depth > max_depth or visited > _MAX_EIP712_NODES:
            return True
        if isinstance(cur, dict):
            for v in cur.values():
                if isinstance(v, (dict, list, tuple)):
                    stack.append((v, depth + 1))
        elif isinstance(cur, (list, tuple)):
            for item in cur:
                if isinstance(item, (dict, list, tuple)):
                    stack.append((item, depth + 1))
    return False


def _looks_like_disguised_eip712_permit(primary_type: str, message: dict[str, Any]) -> bool:
    if primary_type in PERMIT_PRIMARY_TYPES:
        return True
    if _exceeds_max_depth(message):
        return False  # _validate_eip712_domain refuses it as invalid_eip712_message
    stack: list[tuple[Any, int]] = [(message, 0)]
    while stack:
        cur, depth = stack.pop()
        if isinstance(cur, (list, tuple)):
            stack.extend((c, depth + 1) for c in cur if isinstance(c, (dict, list, tuple)))
            continue
        keys = {str(k).lower() for k in cur}
        # Signatures that move or delegate assets without an on-chain approval. No spender field, so the
        # grant path refuses them until a decoder exists: EIP-3009, operator grants, Seaport, Safe.
        if any(shape <= keys for shape in _AUTHORITY_SHAPES):
            return True
        # EIP-2612 / DAI permit shape under a renamed primaryType.
        if "spender" in keys and ({"value", "allowed", "amount"} & keys) and (
            {"deadline", "expiry", "nonce", "expiration"} & keys
        ):
            return True
        # Permit2 AllowanceTransfer (details) or SignatureTransfer (permitted) shape under a renamed primaryType.
        if "spender" in keys:
            for container_key in ("details", "permitted"):
                if container_key in keys:
                    val = cur.get(container_key)
                    if isinstance(val, dict):
                        dkeys = {str(k).lower() for k in val}
                        if {"token", "amount"} <= dkeys:
                            return True
                    if isinstance(val, (list, tuple)) and val and isinstance(val[0], dict):
                        dkeys = {str(k).lower() for k in val[0]}
                        if {"token", "amount"} <= dkeys:
                            return True
        # A permit nested in a wrapper struct or array is still a permit.
        stack.extend((v, depth + 1) for v in cur.values() if isinstance(v, (dict, list, tuple)))
    return False


def _walk_metadata_strings(obj: Any) -> list[str]:
    found: list[str] = []
    stack: list[Any] = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, str):
            found.append(cur)
        elif isinstance(cur, dict):
            for k, v in cur.items():
                if isinstance(k, str):
                    found.append(k)
                stack.append(v)
        elif isinstance(cur, (list, tuple)):
            stack.extend(cur)
    return found


@dataclass(frozen=True)
class ActiveContext:
    chain_family: ChainFamily
    chain_id: str
    account: str
    rendering_version: int
    session_id: bytes
    device_generation: int
    selection_epoch: int


@dataclass(frozen=True)
class SimulationObservation:
    provider: str
    chain_id: str
    account: str
    payload_hash: bytes
    block_hash: bytes
    block_number: int
    result_hash: bytes
    status: SimulationStatus
    simulated_at: int
    recipient_has_code: bool = False
    recipient_is_precompile: bool = False
    state_changed_after_simulation: bool = False
    detected_token_or_authority_effect: bool = False


@dataclass(frozen=True)
class TezosProtocolCapabilities:
    provider: str
    chain_id: str
    block_hash: bytes
    protocol_hash: str
    tz5_account_enable: bool
    tz4_reveal_proof_required: bool = True
    allow_tz4_delegate_enable: bool = False
    admitted_source_prefixes: tuple[str, ...] = ("tz1",)


@dataclass(frozen=True)
class NameResolutionRead:
    provider: str
    name: str
    resolved_address: str
    chain_id: str


@dataclass(frozen=True)
class IosConfirmation:
    device_id: str
    device_generation: int
    approval_digest: bytes
    authenticator: bytes


@dataclass(frozen=True)
class PolicyConfig:
    curated_tokens: frozenset[Asset] = frozenset()
    curated_spenders: frozenset[tuple[str, str]] = frozenset()  # (chain_id, normalized_addr)
    curated_eip7702_delegates: frozenset[tuple[str, str]] = frozenset()
    enrolled_ios_devices: dict[str, bytes] = field(default_factory=dict)  # device_id -> auth key
    known_recipient_networks: dict[str, frozenset[str]] = field(default_factory=dict)
    raw_token_caps: dict[Asset, int] = field(default_factory=dict)
    web_native_limit_units: int = 100
    web_token_limits: dict[Asset, int] = field(default_factory=dict)  # raw units; absent means iOS
    web_network_cost_limits: dict[str, int] = field(  # by decoded fact; absent means iOS
        default_factory=lambda: {"max_fee_wei": 2 * 10**15, "max_cost_mutez": 10**6}
    )
    no_simulation_native_limit_units: int = 0
    max_simulation_age_secs: int = DEFAULT_MAX_SIMULATION_AGE_SECS
    max_approval_lifetime_secs: int = MAX_APPROVAL_LIFETIME_SECS
    unlimited_unknown_spender_opt_in_origins: frozenset[tuple[str, str]] = frozenset()  # (chain_id, origin)
    allow_uncurated_eip7702_delegate: bool = False


@dataclass(frozen=True)
class SigningRequest:
    kind: RequestKind
    chain_family: ChainFamily
    chain_id: str
    account: str
    payload_bytes: bytes
    # Transfer / call fields
    recipient: str | None = None
    value_units: int = 0
    asset: Asset | None = None
    token_reads: tuple[Read, Read] | None = None
    token_block: str = ""
    # Grant / approval / permit fields
    spender: str | None = None
    grant_amount: int | None = None
    grant_unlimited: bool = False
    grant_revocation: bool = False
    grant_expiry: int | None = None
    # EIP-712 fields
    eip712_domain: dict[str, Any] | None = None
    eip712_primary_type: str | None = None
    eip712_message: dict[str, Any] | None = None
    # EIP-7702 fields
    eip7702_authorizations: tuple[tuple[int, str], ...] = ()  # (auth_chain_id, delegate_address)
    # Solana fields
    solana_durable_nonce: bool = False
    solana_nonce_account: str | None = None
    solana_nonce_authority: str | None = None
    # Tezos fields
    tezos_operation_kind: str | None = None
    tezos_tz4_proof: bytes | None = None
    tezos_protocol_reads: tuple[TezosProtocolCapabilities, TezosProtocolCapabilities] | None = None
    # Name-service resolution metadata
    name_resolution_reads: tuple[NameResolutionRead, NameResolutionRead] | None = None
    # Simulation observations (primary, secondary); None for non-simulated messages
    simulations: tuple[SimulationObservation, SimulationObservation] | None = None
    # Arbitrary payload encoding hint
    arbitrary_scheme: Literal["evm_personal_sign", "tezos_micheline", "solana_sign_message"] | None = None
    # Optional ABI / entrypoint decoding metadata for unknown contract calls
    decoded_entrypoint: str | None = None
    dapp_origin: str | None = None
    metadata_labels: tuple[str, ...] = ()
    # Facts read from payload_bytes that no field above carries (fees, token account, raw call data)
    decoded_facts: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class ApprovalRecord:
    digest: bytes
    category: PolicyCategory
    chain_family: ChainFamily
    chain_id: str
    account: str
    payload_hash: bytes
    simulation_block_hash: bytes
    simulation_result_hash: bytes
    rendering_version: int
    session_id: bytes
    device_generation: int
    selection_epoch: int
    reviewed_at: int
    expires_at: int
    requires_ios: bool


@dataclass(frozen=True)
class PolicyDecision:
    verdict: DecisionVerdict
    category: PolicyCategory | None
    reason: str
    requires_ios: bool = False
    warnings: tuple[str, ...] = ()
    display: dict[str, Any] = field(default_factory=dict)
    approval: ApprovalRecord | None = None


def _encode_lp_bytes(data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + data


def _encode_lp_str(text: str) -> bytes:
    return _encode_lp_bytes(text.encode("utf-8"))


def compute_approval_digest(
    *,
    category: PolicyCategory,
    context: ActiveContext,
    payload_bytes: bytes,
    simulation_block_hash: bytes,
    simulation_result_hash: bytes,
    reviewed_at: int,
    expires_at: int,
    requires_ios: bool,
    review: dict[str, Any],
) -> bytes:
    """Compute canonical SHA3-256 approval binding digest over all bound review inputs."""
    body = b"".join(
        (
            DOMAIN_SEPARATOR,
            _encode_lp_str(category),
            _encode_lp_str(context.chain_family),
            _encode_lp_str(context.chain_id),
            _encode_lp_str(context.account),
            _encode_lp_bytes(payload_bytes),
            hashlib.sha3_256(json.dumps(review, sort_keys=True, separators=(",", ":")).encode()).digest(),
            simulation_block_hash,
            simulation_result_hash,
            struct.pack(">I", context.rendering_version),
            context.session_id,
            struct.pack(
                ">QQQQB",
                context.device_generation,
                context.selection_epoch,
                reviewed_at,
                expires_at,
                1 if requires_ios else 0,
            ),
        )
    )
    return hashlib.sha3_256(body).digest()


def classify_request(request: SigningRequest) -> PolicyCategory:
    """Resolve policy category using explicit precedence for overlapping request types."""
    # Tier 1: EIP-7702 authorization always wins over transfer, grant, or contract call.
    if request.kind == "eip7702_authorization" or bool(request.eip7702_authorizations):
        return "eip7702_authorization"
    # Tier 2: Grants (approvals, permits, operator grants, delegations), including
    # EIP-712 messages that match canonical or structurally disguised permits.
    if request.kind in GRANT_KINDS:
        return "grant"
    if (
        request.kind == "eip712_typed_message"
        and request.eip712_primary_type is not None
        and isinstance(request.eip712_message, dict)
        and _looks_like_disguised_eip712_permit(request.eip712_primary_type, request.eip712_message)
    ):
        return "grant"
    # Tier 3: Non-permit EIP-712 typed message.
    if request.kind == "eip712_typed_message":
        return "typed_message"
    # Tier 4: Native/token transfers and Tezos reveal.
    if request.kind in ("native_transfer", "token_transfer", "tezos_reveal"):
        return "transfer"
    # Tier 5: Unknown contract calls.
    if request.kind == "unknown_contract_call":
        return "unknown_contract_call"
    # Tier 6: Arbitrary payloads.
    return "arbitrary_payload"


def _validate_context(context: ActiveContext) -> str | None:
    if context.chain_family not in ("evm", "solana", "tezos"):
        return "unsupported_chain_family"
    if not isinstance(context.chain_id, str) or not context.chain_id:
        return "invalid_chain_id"
    if not _validate_address_for_family(context.chain_family, context.account):
        return "invalid_active_account"
    if not _is_uint(context.rendering_version, (1 << 32) - 1) or context.rendering_version == 0:
        return "invalid_rendering_version"
    if not isinstance(context.session_id, bytes) or len(context.session_id) != 32:
        return "invalid_session_id"
    if not _is_uint(context.device_generation, (1 << 64) - 1):
        return "invalid_device_generation"
    if not _is_uint(context.selection_epoch, (1 << 64) - 1):
        return "invalid_selection_epoch"
    return None


def _validate_simulation_pair(
    sims: tuple[SimulationObservation, SimulationObservation] | None,
    *,
    context: ActiveContext,
    payload_hash: bytes,
    now: int,
    max_age_secs: int,
    allow_unavailable_within_limit: bool = False,
) -> tuple[str | None, bytes, bytes, bool]:
    """Validate two-provider simulation agreement, freshness, and outcome.

    Returns (refusal_reason, block_hash, result_hash, unavailable_warning).
    """
    if sims is None or len(sims) != 2:
        if allow_unavailable_within_limit:
            return None, b"\x00" * 32, b"\x00" * 32, True
        return "simulation_missing", b"", b"", False

    first, second = sims
    if (
        not first.provider
        or not second.provider
        or first.provider == second.provider
    ):
        return "provider_disagreement", b"", b"", False

    for obs in (first, second):
        if obs.chain_id != context.chain_id or obs.account != context.account:
            return "simulation_context_mismatch", b"", b"", False
        if obs.payload_hash != payload_hash:
            return "simulation_payload_mismatch", b"", b"", False
        if not isinstance(obs.block_hash, bytes) or len(obs.block_hash) != 32:
            return "invalid_simulation_evidence", b"", b"", False
        if not isinstance(obs.result_hash, bytes) or len(obs.result_hash) != 32:
            return "invalid_simulation_evidence", b"", b"", False
        if not _is_uint(obs.block_number, (1 << 64) - 1):
            return "invalid_simulation_evidence", b"", b"", False
        if not _is_uint(obs.simulated_at, (1 << 64) - 1):
            return "stale_simulation", b"", b"", False
        if obs.simulated_at > now or (now - obs.simulated_at) > max_age_secs:
            return "stale_simulation", b"", b"", False
        if obs.state_changed_after_simulation:
            return "state_changed_after_simulation", b"", b"", False

    if (
        first.block_hash != second.block_hash
        or first.block_number != second.block_number
        or first.result_hash != second.result_hash
        or first.status != second.status
        or first.recipient_has_code != second.recipient_has_code
        or first.recipient_is_precompile != second.recipient_is_precompile
        or first.detected_token_or_authority_effect != second.detected_token_or_authority_effect
    ):
        return "provider_disagreement", b"", b"", False

    if first.status == "failed":
        return "simulation_failed", b"", b"", False
    if first.status == "unavailable":
        if allow_unavailable_within_limit:
            return None, first.block_hash, first.result_hash, True
        return "simulation_unavailable", b"", b"", False
    if first.status != "success":
        return "invalid_simulation_evidence", b"", b"", False

    return None, first.block_hash, first.result_hash, False


def _validate_tezos_protocol(
    reads: tuple[TezosProtocolCapabilities, TezosProtocolCapabilities] | None,
    *,
    context: ActiveContext,
    request: SigningRequest,
) -> str | None:
    if reads is None or len(reads) != 2:
        return "tezos_protocol_capabilities_missing"
    first, second = reads
    if not first.provider or not second.provider or first.provider == second.provider:
        return "provider_disagreement"
    if first.chain_id != context.chain_id or second.chain_id != context.chain_id:
        return "tezos_protocol_context_mismatch"
    if (
        first.block_hash != second.block_hash
        or first.protocol_hash != second.protocol_hash
        or first.tz5_account_enable != second.tz5_account_enable
        or first.tz4_reveal_proof_required != second.tz4_reveal_proof_required
        or first.allow_tz4_delegate_enable != second.allow_tz4_delegate_enable
        or first.admitted_source_prefixes != second.admitted_source_prefixes
    ):
        return "provider_disagreement"

    # DEC-027 source account admission gate.
    source_prefix = context.account[:3]
    if source_prefix not in first.admitted_source_prefixes:
        return "unadmitted_tezos_source_type"

    # Delegation capability gates (U025 validate.ml): tz5 accounts cannot be delegates
    # even when tz5_account_enable is true; tz4 delegates require allow_tz4_delegate_enable.
    if request.kind == "tezos_delegation" or request.tezos_operation_kind == "delegation":
        for delegate in (request.spender, request.recipient):
            if delegate and delegate.startswith("tz5"):
                return "tz5_delegate_not_allowed"
            if delegate and delegate.startswith("tz4") and not first.allow_tz4_delegate_enable:
                return "tz4_delegate_disabled_by_protocol"

    # DEC-019 tz5 protocol gating on manager operation source and destination/spender.
    if source_prefix == "tz5" and not first.tz5_account_enable:
        return "tz5_disabled_by_protocol"
    for target in (request.recipient, request.spender):
        if target and target.startswith("tz5") and not first.tz5_account_enable:
            return "tz5_disabled_by_protocol"

    # DEC-019 reveal proof-of-possession checks:
    # - tz4 reveals require a non-zero 96-byte proof field (cryptographic BLS12-381 verification
    #   runs in U025 node simulation/application, not offline).
    # - non-BLS reveals (tz1/tz2/tz3/tz5) must not carry a reveal proof.
    if request.kind == "tezos_reveal" or request.tezos_operation_kind == "reveal":
        if source_prefix == "tz4" and first.tz4_reveal_proof_required:
            proof = request.tezos_tz4_proof
            if not isinstance(proof, bytes) or len(proof) != 96 or proof == b"\x00" * 96:
                return "missing_or_invalid_tz4_proof"
        elif source_prefix != "tz4" and request.tezos_tz4_proof is not None:
            return "unexpected_reveal_proof_for_non_bls"

    return None


def _validate_name_resolution(
    reads: tuple[NameResolutionRead, NameResolutionRead] | None,
    *,
    chain_id: str,
    recipient: str | None,
) -> tuple[str | None, str | None]:
    if reads is None:
        return None, None
    if len(reads) != 2:
        return "provider_disagreement", None
    first, second = reads
    if not first.provider or not second.provider or first.provider == second.provider:
        return "provider_disagreement", None
    if (
        first.name != second.name
        or first.resolved_address != second.resolved_address
        or first.chain_id != second.chain_id
        or first.chain_id != chain_id
    ):
        return "provider_disagreement", None
    if _has_malicious_metadata(first.name):
        return "malicious_metadata", None
    if recipient is None or (
        first.resolved_address.lower() != recipient.lower()
        if _is_valid_evm_address(recipient)
        else first.resolved_address != recipient
    ):
        return "name_resolution_mismatch", None
    return None, first.name


def _validate_eip712_domain(
    request: SigningRequest,
    context: ActiveContext,
) -> tuple[str | None, dict[str, Any]]:
    domain = request.eip712_domain
    if not isinstance(domain, dict) or _exceeds_max_depth(domain):
        return "invalid_eip712_domain", {}
    if not isinstance(request.eip712_primary_type, str) or not request.eip712_primary_type:
        return "invalid_eip712_primary_type", {}
    if not isinstance(request.eip712_message, dict) or _exceeds_max_depth(request.eip712_message):
        return "invalid_eip712_message", {}
    try:
        json.dumps(request.eip712_message, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        return "invalid_eip712_message", {}
    try:
        json.dumps(domain, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        return "invalid_eip712_domain", {}

    # Check all strings in domain, primaryType, and message for bidi / control spoofing.
    for text in (
        [request.eip712_primary_type]
        + _walk_metadata_strings(domain)
        + _walk_metadata_strings(request.eip712_message)
    ):
        if _has_malicious_metadata(text):
            return "malicious_metadata", {}

    domain_chain_id = domain.get("chainId")
    if type(domain_chain_id) is not int or domain_chain_id <= 0:
        return "eip712_invalid_domain_chain_id", {}
    if str(domain_chain_id) != context.chain_id:
        return "eip712_domain_chain_id_mismatch", {}

    verifying_contract = domain.get("verifyingContract")
    if verifying_contract is not None and not _is_valid_evm_address(verifying_contract):
        return "eip712_invalid_verifying_contract", {}

    return None, {
        "primary_type": request.eip712_primary_type,
        "domain_name": domain.get("name", ""),
        "domain_chain_id": domain_chain_id,
        "verifying_contract": verifying_contract,
        "message": dict(request.eip712_message),
    }


def _parse_micheline_node(data: bytes, offset: int, depth: int = 0) -> int | None:
    """Validate complete Tezos Micheline binary encoding and return next offset, or None."""
    if depth > 32 or offset >= len(data):
        return None
    tag = data[offset]
    pos = offset + 1

    if tag == 0x00:  # Zarith signed integer
        if pos >= len(data):
            return None
        while data[pos] & 0x80:
            pos += 1
            if pos >= len(data):
                return None
        return pos + 1

    if tag in (0x01, 0x0A):  # String or Bytes: 4-byte BE length + payload
        if pos + 4 > len(data):
            return None
        length = struct.unpack_from(">I", data, pos)[0]
        pos += 4
        if pos + length > len(data):
            return None
        return pos + length

    if tag == 0x02:  # Sequence: 4-byte BE byte length + packed child nodes
        if pos + 4 > len(data):
            return None
        length = struct.unpack_from(">I", data, pos)[0]
        pos += 4
        end = pos + length
        if end > len(data):
            return None
        while pos < end:
            nxt = _parse_micheline_node(data, pos, depth + 1)
            if nxt is None or nxt > end:
                return None
            pos = nxt
        return end

    if tag in (0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09):  # Prim forms
        if pos >= len(data):
            return None
        pos += 1  # prim opcode
        if tag in (0x05, 0x06):
            nxt = _parse_micheline_node(data, pos, depth + 1)
            if nxt is None:
                return None
            pos = nxt
        elif tag in (0x07, 0x08):
            for _ in range(2):
                nxt = _parse_micheline_node(data, pos, depth + 1)
                if nxt is None:
                    return None
                pos = nxt
        elif tag == 0x09:
            if pos + 4 > len(data):
                return None
            args_len = struct.unpack_from(">I", data, pos)[0]
            pos += 4
            args_end = pos + args_len
            if args_end > len(data):
                return None
            while pos < args_end:
                nxt = _parse_micheline_node(data, pos, depth + 1)
                if nxt is None or nxt > args_end:
                    return None
                pos = nxt
        if tag in (0x04, 0x06, 0x08, 0x09):
            if pos + 4 > len(data):
                return None
            annots_len = struct.unpack_from(">I", data, pos)[0]
            pos += 4
            if pos + annots_len > len(data):
                return None
            pos += annots_len
        return pos

    return None


def _evaluate_arbitrary_payload(
    request: SigningRequest,
) -> tuple[str | None, dict[str, Any]]:
    payload = request.payload_bytes
    if not payload:
        return "empty_payload", {}

    # Refuse any payload that parses as a transaction on ANY supported chain.
    disguised = _looks_like_supported_chain_transaction(payload)
    if disguised is not None:
        return f"disguised_transaction:{disguised}", {}

    if _is_raw_hash_payload(payload):
        return "raw_hash_refused", {}

    scheme = request.arbitrary_scheme
    if request.chain_family == "evm":
        if scheme not in (None, "evm_personal_sign"):
            return "unsupported_arbitrary_scheme", {}
        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError:
            return "non_utf8_payload_refused", {}
        if _TEXT_FORBIDDEN_RE.search(text):
            return "malicious_metadata", {}
        return None, {"scheme": "evm_personal_sign", "text": text}

    if request.chain_family == "tezos":
        if scheme not in (None, "tezos_micheline"):
            return "unsupported_arbitrary_scheme", {}
        if len(payload) < 2 or payload[0] != 0x05:
            return "tezos_non_micheline_payload_refused", {}
        if payload[1] > 0x0A:
            return "tezos_invalid_micheline_tag", {}
        end = _parse_micheline_node(payload, 1)
        if end != len(payload):
            return "tezos_malformed_micheline_payload", {}
        return None, {
            "scheme": "tezos_micheline",
            "micheline_prefix": "05",
            "byte_len": len(payload),
            "undecoded_hex": payload.hex(),
        }

    if request.chain_family == "solana":
        if scheme not in (None, "solana_sign_message"):
            return "unsupported_arbitrary_scheme", {}
        if payload.startswith(_SOLANA_OFFCHAIN_PREFIX):
            prefix_len = len(_SOLANA_OFFCHAIN_PREFIX)
            # Spec v0: 16-byte prefix + 1-byte version (0) + 1-byte format (0=ASCII, 1=UTF-8)
            # + 2-byte LE message length + exact message bytes.
            if len(payload) < prefix_len + 5:
                return "malformed_solana_offchain_message", {}
            version = payload[prefix_len]
            if version != 0x00:
                return "unsupported_solana_offchain_version", {}
            msg_format = payload[prefix_len + 1]
            if msg_format not in (0x00, 0x01):
                return "malformed_solana_offchain_message", {}
            msg_len = struct.unpack_from("<H", payload, prefix_len + 2)[0]
            body = payload[prefix_len + 4 :]
            if msg_len == 0 or len(body) != msg_len:
                return "malformed_solana_offchain_message", {}
            try:
                text = body.decode("ascii" if msg_format == 0x00 else "utf-8")
            except UnicodeDecodeError:
                return "malformed_solana_offchain_message", {}
            if _TEXT_FORBIDDEN_RE.search(text):
                return "malicious_metadata", {}
            return None, {"scheme": "solana_offchain_v0", "text": text, "byte_len": len(payload)}
        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError:
            return "non_utf8_payload_refused", {}
        if _TEXT_FORBIDDEN_RE.search(text):
            return "malicious_metadata", {}
        return None, {"scheme": "solana_utf8_message", "text": text}

    return "unsupported_chain_family", {}


def evaluate_request(
    request: SigningRequest,
    context: ActiveContext,
    config: PolicyConfig,
    *,
    now: int,
    reviewed_at: int,
    expires_at: int,
) -> PolicyDecision:
    """Evaluate a signing request and produce either a refusal or a bound approval record."""
    ctx_err = _validate_context(context)
    if ctx_err is not None:
        return PolicyDecision("refuse", None, ctx_err)

    if not _is_uint(now, (1 << 64) - 1) or not _is_uint(reviewed_at, (1 << 64) - 1) or not _is_uint(
        expires_at, (1 << 64) - 1
    ):
        return PolicyDecision("refuse", None, "invalid_timestamps")
    if expires_at <= reviewed_at or (expires_at - reviewed_at) > config.max_approval_lifetime_secs:
        return PolicyDecision("refuse", None, "invalid_approval_lifetime")
    if not (reviewed_at <= now < expires_at):
        return PolicyDecision("refuse", None, "approval_outside_validity_window")

    if not isinstance(request.payload_bytes, bytes) or not request.payload_bytes:
        return PolicyDecision("refuse", None, "empty_payload")
    if request.chain_family != context.chain_family:
        return PolicyDecision("refuse", None, "chain_family_mismatch")
    if request.chain_id != context.chain_id:
        return PolicyDecision("refuse", None, "chain_id_mismatch")
    if request.account != context.account:
        return PolicyDecision("refuse", None, "account_mismatch")
    if not _is_uint(request.value_units, UINT256_MAX):
        return PolicyDecision("refuse", None, "invalid_value_units")

    # Reject malicious metadata labels upfront.
    for label in request.metadata_labels:
        if _has_malicious_metadata(label):
            return PolicyDecision("refuse", None, "malicious_metadata")
    if request.decoded_entrypoint is not None and _has_malicious_metadata(request.decoded_entrypoint):
        return PolicyDecision("refuse", None, "malicious_metadata")
    if request.dapp_origin is not None and _has_malicious_metadata(request.dapp_origin):
        return PolicyDecision("refuse", None, "malicious_metadata")

    category = classify_request(request)
    payload_hash = hashlib.sha3_256(request.payload_bytes).digest()
    warnings: list[str] = []
    display: dict[str, Any] = {
        "chain_family": context.chain_family,
        "chain_id": context.chain_id,
        "account": context.account,
        "category": category,
    }
    requires_ios = False
    if request.dapp_origin is not None:
        display["dapp_origin"] = request.dapp_origin
    if request.decoded_facts:
        display["decoded"] = dict(request.decoded_facts)
        for name, units in request.decoded_facts:
            if name in NETWORK_COST_FACTS and int(units) > config.web_network_cost_limits.get(name, 0):
                warnings.append("high_network_cost")
                requires_ios = True
    if category not in ("typed_message", "arbitrary_payload"):
        display["value_units"] = str(request.value_units)
        if request.recipient is not None:
            display["recipient"] = request.recipient
    if request.asset is not None:
        if request.asset.chain != context.chain_id:
            return PolicyDecision("refuse", category, "asset_chain_mismatch")
        display["token_contract"] = request.asset.contract
        display["token_id"] = request.asset.token_id

    if context.chain_family == "evm":
        network_name = EVM_CHAIN_NAMES.get(context.chain_id)
        if network_name is None:
            return PolicyDecision("refuse", category, "unsupported_evm_chain")
        display["network_name"] = network_name

    # Tezos protocol capability gate applies to every on-chain Tezos operation.
    if context.chain_family == "tezos" and category != "arbitrary_payload":
        tezos_err = _validate_tezos_protocol(
            request.tezos_protocol_reads, context=context, request=request
        )
        if tezos_err is not None:
            return PolicyDecision("refuse", category, tezos_err)

    # Solana durable-nonce rule (Plan section 6 & Q-31).
    if context.chain_family == "solana" and request.solana_durable_nonce:
        if not request.solana_nonce_account or not _is_valid_solana_address(request.solana_nonce_account):
            return PolicyDecision("refuse", category, "invalid_durable_nonce_account")
        if (
            not request.solana_nonce_authority
            or request.solana_nonce_authority != context.account
        ):
            return PolicyDecision("refuse", category, "durable_nonce_foreign_authority")
        warnings.append("does_not_expire")
        display["expiry_behavior"] = "does not expire"
        display["nonce_account"] = request.solana_nonce_account
        display["nonce_authority"] = request.solana_nonce_authority
        requires_ios = True

    # Name-service resolution check (if recipient was resolved from a name).
    if request.name_resolution_reads is not None:
        name_err, resolved_name = _validate_name_resolution(
            request.name_resolution_reads,
            chain_id=context.chain_id,
            recipient=request.recipient,
        )
        if name_err is not None:
            return PolicyDecision("refuse", category, name_err)
        display["resolved_from"] = resolved_name

    # EVM wrong-network safeguard when recipient is known only on another EVM network.
    if context.chain_family == "evm" and request.recipient is not None:
        if not _is_valid_evm_address(request.recipient):
            return PolicyDecision("refuse", category, "invalid_recipient_address")
        known_chains = config.known_recipient_networks.get(request.recipient.lower())
        if known_chains and context.chain_id not in known_chains:
            warnings.append("recipient_known_only_on_other_network")
            display["recipient_known_networks"] = sorted(known_chains)

    if (
        category in ("eip7702_authorization", "transfer", "unknown_contract_call")
        and any(obs.detected_token_or_authority_effect for obs in request.simulations or ())
        and request.kind != "token_transfer"
    ):
        warnings.append("token_or_authority_effect")
        requires_ios = True

    # Category-specific rules & simulation requirements.
    sim_block_hash = b"\x00" * 32
    sim_result_hash = b"\x00" * 32

    if category == "arbitrary_payload":
        arb_err, arb_display = _evaluate_arbitrary_payload(request)
        if arb_err is not None:
            return PolicyDecision("refuse", category, arb_err)
        display.update(arb_display)
        if "undecoded_hex" in arb_display:
            warnings.append("undecoded_micheline")
            requires_ios = True

    elif category == "typed_message":
        if context.chain_family != "evm":
            return PolicyDecision("refuse", category, "eip712_requires_evm")
        eip712_err, eip712_display = _validate_eip712_domain(request, context)
        if eip712_err is not None:
            return PolicyDecision("refuse", category, eip712_err)
        display.update(eip712_display)

    elif category == "eip7702_authorization":
        if context.chain_family != "evm":
            return PolicyDecision("refuse", category, "eip7702_requires_evm")
        if not request.eip7702_authorizations:
            return PolicyDecision("refuse", category, "eip7702_missing_authorizations")
        # Precedence picks the category; it must not skip the rules of the request it overrides.
        # Until the grant and token rules are composed here, refuse the combination.
        if (
            request.kind not in ("eip7702_authorization", "native_transfer")
            or request.spender is not None
            or request.grant_amount is not None
            or request.grant_unlimited
            or request.grant_revocation
            or request.asset is not None
            or request.eip712_message is not None
        ):
            return PolicyDecision("refuse", category, "eip7702_combined_request_unsupported")
        requires_ios = True
        delegates: list[str] = []
        for auth_chain_id, delegate_addr in request.eip7702_authorizations:
            if type(auth_chain_id) is not int or auth_chain_id < 0:
                return PolicyDecision("refuse", category, "eip7702_invalid_chain_id")
            if auth_chain_id == 0:
                return PolicyDecision("refuse", category, "eip7702_cross_chain_refused")
            if str(auth_chain_id) != context.chain_id:
                return PolicyDecision("refuse", category, "chain_id_mismatch")
            if not _is_valid_evm_address(delegate_addr):
                return PolicyDecision("refuse", category, "eip7702_invalid_delegate")
            normalized = delegate_addr.lower()
            delegates.append(normalized)
            if normalized == ZERO_EVM_ADDRESS:
                warnings.append("eip7702_revocation")
            elif (context.chain_id, normalized) not in config.curated_eip7702_delegates:
                if not config.allow_uncurated_eip7702_delegate:
                    return PolicyDecision("refuse", category, "eip7702_unknown_delegate")
                warnings.append("eip7702_unknown_delegate")
        sim_err, sim_block_hash, sim_result_hash, _ = _validate_simulation_pair(
            request.simulations,
            context=context,
            payload_hash=payload_hash,
            now=now,
            max_age_secs=config.max_simulation_age_secs,
        )
        if sim_err is not None:
            return PolicyDecision("refuse", category, sim_err)
        display["eip7702_delegates"] = delegates

    elif category == "grant":
        # DEC-026: all grants require iOS confirmation regardless of immediate transfer value.
        requires_ios = True

        # If this grant arrived via EIP-712 (canonical or disguised permit), validate EIP-712 domain too.
        is_offchain_permit = request.kind in ("eip712_permit", "eip712_typed_message")
        if is_offchain_permit:
            if context.chain_family != "evm":
                return PolicyDecision("refuse", category, "eip712_requires_evm")
            eip712_err, eip712_display = _validate_eip712_domain(request, context)
            if eip712_err is not None:
                return PolicyDecision("refuse", category, eip712_err)
            display.update(eip712_display)

        # Extract spender from explicit field or EIP-712 message.
        if not is_offchain_permit and (
            request.eip712_message is not None or request.eip712_primary_type is not None
        ):
            return PolicyDecision("refuse", category, "unexpected_eip712_fields")
        spender = request.spender
        if spender is None and isinstance(request.eip712_message, dict):
            msg_spender = request.eip712_message.get("spender")
            if isinstance(msg_spender, str):
                spender = msg_spender
        if spender is None or not _validate_address_for_family(context.chain_family, spender):
            return PolicyDecision("refuse", category, "invalid_grant_spender")

        message = request.eip712_message if is_offchain_permit else None
        if isinstance(message, dict):
            nested = message.get("details", message.get("permitted"))
            nested = nested if isinstance(nested, list) else [nested]
            amounts = [message[k] for k in ("value", "amount") if k in message]
            amounts += [e["amount"] for e in nested if isinstance(e, dict) and "amount" in e]
            if (
                (request.spender is not None and request.spender.lower() != str(message.get("spender")).lower())
                or (request.grant_amount is not None and amounts != [request.grant_amount])
                or ("allowed" in message and amounts)
                or (nested != [None] and {"value", "amount"} & message.keys())
            ):
                return PolicyDecision("refuse", category, "contradictory_grant_fields")
        if request.grant_revocation and (
            request.kind == "spl_set_authority" or request.grant_unlimited or request.grant_amount
        ):
            return PolicyDecision("refuse", category, "contradictory_grant_fields")

        norm_spender = spender.lower() if context.chain_family == "evm" else spender
        spender_curated = (context.chain_id, norm_spender) in config.curated_spenders

        # Determine whether grant is unlimited and extract all bounded amounts (fail closed if missing).
        grant_amount = request.grant_amount
        batch_amounts: list[int] = []
        malformed_batch_amount = False
        if grant_amount is None and isinstance(request.eip712_message, dict):
            for key in ("value", "amount"):
                cand = request.eip712_message.get(key)
                if type(cand) is int:
                    grant_amount = cand
                    break
            for container_key in ("details", "permitted"):
                container_val = request.eip712_message.get(container_key)
                if grant_amount is None and isinstance(container_val, dict):
                    cand = container_val.get("amount")
                    if type(cand) is int:
                        grant_amount = cand
                        break
                elif isinstance(container_val, list):
                    if not container_val:
                        malformed_batch_amount = True
                        break
                    for entry in container_val:
                        if isinstance(entry, dict) and type(entry.get("amount")) is int:
                            batch_amounts.append(entry["amount"])
                        else:
                            malformed_batch_amount = True
                            break
                    if batch_amounts or malformed_batch_amount:
                        break

        if malformed_batch_amount:
            return PolicyDecision("refuse", category, "missing_grant_amount")
        if request.grant_revocation and (
            (type(grant_amount) is int and grant_amount != 0) or any(a != 0 for a in batch_amounts)
        ):
            return PolicyDecision("refuse", category, "contradictory_grant_fields")

        is_dai_revocation = (
            isinstance(request.eip712_message, dict) and request.eip712_message.get("allowed") is False
        )
        is_revocation = request.grant_revocation or is_dai_revocation
        is_unlimited = request.grant_unlimited and not is_revocation
        if not is_revocation and (
            request.kind in ("spl_set_authority", "fa2_update_operators")
            or (request.kind == "nft_approval" and request.grant_unlimited)
            or (request.kind == "spl_approve" and type(grant_amount) is int and grant_amount >= SPL_U64_MAX)
            or (context.chain_family == "evm" and type(grant_amount) is int and grant_amount >= EVM_UNLIMITED_THRESHOLD)
            or (context.chain_family == "evm" and any(a >= EVM_UNLIMITED_THRESHOLD for a in batch_amounts))
            or (isinstance(request.eip712_message, dict) and request.eip712_message.get("allowed") is True)
            or (request.eip712_primary_type == "PermitForAll")
            or (
                isinstance(message, dict)
                and "details" in message
                and any(
                    a >= PERMIT2_ALLOWANCE_UNLIMITED
                    for a in (*batch_amounts, *([grant_amount] if type(grant_amount) is int else []))
                )
            )
        ):
            is_unlimited = True

        # Fail closed when an amount-bearing grant omits a decoded amount.
        requires_decoded_amount = (
            request.kind in ("erc20_approve", "spl_approve") or is_offchain_permit
        )
        if (
            requires_decoded_amount
            and not is_revocation
            and not is_unlimited
            and grant_amount is None
            and not batch_amounts
        ):
            return PolicyDecision("refuse", category, "missing_grant_amount")

        if grant_amount is not None and not _is_uint(grant_amount, UINT256_MAX):
            return PolicyDecision("refuse", category, "invalid_grant_amount")
        if any(not _is_uint(a, UINT256_MAX) for a in batch_amounts):
            return PolicyDecision("refuse", category, "invalid_grant_amount")
        if request.kind == "spl_approve" and grant_amount is not None and grant_amount > SPL_U64_MAX:
            return PolicyDecision("refuse", category, "amount_exceeds_spl_u64")

        normalized_origin = request.dapp_origin.strip().lower() if request.dapp_origin else None
        origin_opted_in = (
            normalized_origin is not None
            and (context.chain_id, normalized_origin) in config.unlimited_unknown_spender_opt_in_origins
        )
        if is_unlimited and not spender_curated:
            if not origin_opted_in:
                return PolicyDecision("refuse", category, "unlimited_grant_unknown_spender")
            warnings.append("unlimited_grant")
            warnings.append("unknown_spender")
        else:
            if is_unlimited:
                warnings.append("unlimited_grant")
            if not spender_curated and not is_revocation:
                warnings.append("unknown_spender")

        # Validate token decimals if asset & reads are provided for a bounded token grant.
        if request.asset is not None and request.token_reads is not None and grant_amount is not None:
            amt_display = token_amount(
                request.asset,
                grant_amount,
                request.token_block,
                request.token_reads[0],
                request.token_reads[1],
                config.raw_token_caps,
            )
            if amt_display.verdict == "refuse":
                return PolicyDecision("refuse", category, f"token_amount_refused:{amt_display.reason}")
            if amt_display.verdict == "raw_warning":
                warnings.append("unknown_decimals")
            display["grant_amount_display"] = amt_display.amount

        # On-chain grants require two-provider simulation; off-chain EIP-712 permits are not simulated.
        if not is_offchain_permit:
            sim_err, sim_block_hash, sim_result_hash, _ = _validate_simulation_pair(
                request.simulations,
                context=context,
                payload_hash=payload_hash,
                now=now,
                max_age_secs=config.max_simulation_age_secs,
            )
            if sim_err is not None:
                return PolicyDecision("refuse", category, sim_err)

        display["spender"] = spender
        display["spender_curated"] = spender_curated
        display["unlimited"] = is_unlimited
        display["revocation"] = is_revocation
        if request.dapp_origin is not None:
            display["dapp_origin"] = request.dapp_origin
        if grant_amount is not None:
            display["grant_amount"] = str(grant_amount)
        if batch_amounts:
            display["grant_batch_amounts"] = [str(a) for a in batch_amounts]
        grant_expiry = request.grant_expiry
        if grant_expiry is None and isinstance(request.eip712_message, dict):
            for key in ("deadline", "expiration", "expiry"):
                cand = request.eip712_message.get(key)
                if type(cand) is int:
                    grant_expiry = cand
                    break
            if grant_expiry is None and isinstance(request.eip712_message.get("details"), dict):
                cand = request.eip712_message["details"].get("expiration")
                if type(cand) is int:
                    grant_expiry = cand
        if grant_expiry is not None:
            display["grant_expiry"] = grant_expiry

    elif category == "transfer":
        if request.kind != "tezos_reveal":
            if request.recipient is None or not _validate_address_for_family(
                context.chain_family, request.recipient
            ):
                return PolicyDecision("refuse", category, "invalid_recipient_address")
            display["recipient"] = request.recipient

        if request.kind == "token_transfer":
            if request.asset is None or request.token_reads is None:
                return PolicyDecision("refuse", category, "token_metadata_missing")
            if request.asset not in config.curated_tokens:
                warnings.append("unknown_token")
            amt_display = token_amount(
                request.asset,
                request.value_units,
                request.token_block,
                request.token_reads[0],
                request.token_reads[1],
                config.raw_token_caps,
            )
            if amt_display.verdict == "refuse":
                return PolicyDecision("refuse", category, f"token_amount_refused:{amt_display.reason}")
            if amt_display.verdict == "raw_warning":
                warnings.append("unknown_decimals")
            display["token_amount"] = amt_display.amount
            display["token_verdict"] = amt_display.verdict
            if request.value_units > config.web_token_limits.get(request.asset, 0):
                requires_ios = True
        else:
            display["value_units"] = str(request.value_units)
            if request.kind == "tezos_reveal" and context.account.startswith("tz4"):
                display["tz4_proof_verification"] = "structural_96b_and_node_simulation"
            if request.value_units > config.web_native_limit_units:
                requires_ios = True

        sim_err, sim_block_hash, sim_result_hash, _ = _validate_simulation_pair(
            request.simulations,
            context=context,
            payload_hash=payload_hash,
            now=now,
            max_age_secs=config.max_simulation_age_secs,
        )
        if sim_err is not None:
            return PolicyDecision("refuse", category, sim_err)

    elif category == "unknown_contract_call":
        # Nobody could say what the call does, so a clean simulation alone is not enough.
        requires_ios = True
        if request.recipient is None or not _validate_address_for_family(
            context.chain_family, request.recipient
        ):
            return PolicyDecision("refuse", category, "invalid_contract_address")
        display["contract"] = request.recipient
        if request.decoded_entrypoint is not None:
            display["entrypoint"] = request.decoded_entrypoint

        # Without assuming an unavailable token price or decimals value, the no-simulation
        # cap is denominated strictly in native base units and refuses if any token/authority
        # effect is detected or if the configured limit is 0 (fail-closed default).
        has_token_effect = bool(
            request.simulations
            and any(obs.detected_token_or_authority_effect for obs in request.simulations)
        )
        allow_no_sim = (
            config.no_simulation_native_limit_units > 0
            and request.value_units <= config.no_simulation_native_limit_units
            and not has_token_effect
        )
        sim_err, sim_block_hash, sim_result_hash, unavailable_warn = _validate_simulation_pair(
            request.simulations,
            context=context,
            payload_hash=payload_hash,
            now=now,
            max_age_secs=config.max_simulation_age_secs,
            allow_unavailable_within_limit=allow_no_sim,
        )
        if sim_err is not None:
            return PolicyDecision("refuse", category, sim_err)
        if unavailable_warn:
            warnings.append("simulation_unavailable")

    # Ensure Tezos protocol capability reads are pinned to the same block as simulation.
    if (
        context.chain_family == "tezos"
        and category != "arbitrary_payload"
        and request.tezos_protocol_reads is not None
        and sim_block_hash != b"\x00" * 32
        and request.tezos_protocol_reads[0].block_hash != sim_block_hash
    ):
        return PolicyDecision("refuse", category, "tezos_protocol_simulation_block_mismatch")

    digest = compute_approval_digest(
        category=category,
        context=context,
        payload_bytes=request.payload_bytes,
        simulation_block_hash=sim_block_hash,
        simulation_result_hash=sim_result_hash,
        reviewed_at=reviewed_at,
        expires_at=expires_at,
        requires_ios=requires_ios,
        review={"kind": request.kind, "warnings": warnings, "display": display},
    )
    record = ApprovalRecord(
        digest=digest,
        category=category,
        chain_family=context.chain_family,
        chain_id=context.chain_id,
        account=context.account,
        payload_hash=payload_hash,
        simulation_block_hash=sim_block_hash,
        simulation_result_hash=sim_result_hash,
        rendering_version=context.rendering_version,
        session_id=context.session_id,
        device_generation=context.device_generation,
        selection_epoch=context.selection_epoch,
        reviewed_at=reviewed_at,
        expires_at=expires_at,
        requires_ios=requires_ios,
    )
    verdict: DecisionVerdict = "allow_with_warnings" if warnings else "allow"
    return PolicyDecision(
        verdict=verdict,
        category=category,
        reason="ok",
        requires_ios=requires_ios,
        warnings=tuple(dict.fromkeys(warnings)),
        display=display,
        approval=record,
    )


def sign_ios_confirmation(
    *,
    device_id: str,
    device_key: bytes,
    device_generation: int,
    approval_digest: bytes,
) -> IosConfirmation:
    """Create an enrolled-device authenticated iOS confirmation over an approval digest."""
    msg = b"".join(
        (
            IOS_CONFIRM_DOMAIN,
            _encode_lp_str(device_id),
            struct.pack(">Q", device_generation),
            approval_digest,
        )
    )
    mac = hmac.new(device_key, msg, hashlib.sha3_256).digest()
    return IosConfirmation(
        device_id=device_id,
        device_generation=device_generation,
        approval_digest=approval_digest,
        authenticator=mac,
    )


def verify_approval(
    approval: ApprovalRecord,
    request: SigningRequest,
    current_context: ActiveContext,
    config: PolicyConfig,
    *,
    now: int,
    ios_confirmation: IosConfirmation | None = None,
) -> tuple[bool, str]:
    """Re-evaluate request against current context and simulation, verifying exact binding."""
    if (
        not _is_uint(now, (1 << 64) - 1)
        or not _is_uint(approval.reviewed_at, (1 << 64) - 1)
        or not _is_uint(approval.expires_at, (1 << 64) - 1)
    ):
        return False, "invalid_timestamps"
    if now < approval.reviewed_at:
        return False, "approval_not_yet_valid"
    if now >= approval.expires_at:
        return False, "approval_expired"

    rechecked = evaluate_request(
        request,
        current_context,
        config,
        now=now,
        reviewed_at=approval.reviewed_at,
        expires_at=approval.expires_at,
    )
    if rechecked.verdict == "refuse" or rechecked.approval is None:
        return False, rechecked.reason

    if not hmac.compare_digest(rechecked.approval.digest, approval.digest):
        return False, "approval_binding_mismatch"

    if rechecked.requires_ios or approval.requires_ios:
        if not isinstance(ios_confirmation, IosConfirmation):
            return False, "ios_confirmation_required"
        device_key = config.enrolled_ios_devices.get(ios_confirmation.device_id)
        if not isinstance(device_key, bytes) or len(device_key) < 32:
            return False, "ios_device_not_enrolled"
        if ios_confirmation.device_generation != current_context.device_generation:
            return False, "ios_device_generation_mismatch"
        if not isinstance(ios_confirmation.approval_digest, bytes) or not hmac.compare_digest(
            ios_confirmation.approval_digest, approval.digest
        ):
            return False, "ios_confirmation_digest_mismatch"
        expected = sign_ios_confirmation(
            device_id=ios_confirmation.device_id,
            device_key=device_key,
            device_generation=current_context.device_generation,
            approval_digest=approval.digest,
        )
        if not isinstance(ios_confirmation.authenticator, bytes) or not hmac.compare_digest(
            ios_confirmation.authenticator, expected.authenticator
        ):
            return False, "ios_confirmation_invalid_authenticator"

    return True, "ok"
