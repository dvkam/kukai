"""Canonical caller byte-decoding and request-verification layer for kukai-signing-policy-v1.

Implements strict, fail-closed canonical byte decoding for EVM (EIP-1559 and EIP-7702
unsigned transactions plus ERC-20/NFT calldata), Tezos (U025 unsigned manager operations:
transaction, reveal, delegation), and Solana (legacy and v0 transaction messages: System
Transfer, AdvanceNonceAccount, SPL Token Approve/SetAuthority).

Closes the caller decoding contract required for issue #21 (P2-10): declared SigningRequest
fields are verified against (or derived directly from) the exact payload_bytes before
evaluate_request or verify_approval runs.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from typing import Any

from experiments.signing_policy.policy import (
    EVM_UNLIMITED_THRESHOLD,
    SPL_U64_MAX,
    ActiveContext,
    ApprovalRecord,
    ChainFamily,
    IosConfirmation,
    NameResolutionRead,
    PolicyConfig,
    PolicyDecision,
    RequestKind,
    SigningRequest,
    SimulationObservation,
    TezosProtocolCapabilities,
    evaluate_request,
    verify_approval,
)
from experiments.token_amounts.policy import Asset, Read

_BASE58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"

_TEZOS_IMPLICIT_PREFIXES: dict[int, bytes] = {
    0x00: b"\x06\xa1\x9f",  # tz1 (Ed25519)
    0x01: b"\x06\xa1\xa1",  # tz2 (secp256k1)
    0x02: b"\x06\xa1\xa4",  # tz3 (P-256)
    0x03: b"\x06\xa1\xa6",  # tz4 (BLS12-381)
    0x04: b"\x06\xa1\xa9",  # tz5 (ML-DSA-44)
}
_TEZOS_KT1_PREFIX = b"\x02\x5a\x79"
TEZOS_COST_PER_BYTE_MUTEZ = 250  # protocol constant cost_per_byte

_TEZOS_PUBKEY_LENGTHS: dict[int, int] = {
    0x00: 32,  # edpk
    0x01: 33,  # sppk
    0x02: 33,  # p2pk
    0x03: 48,  # BLpk (tz4)
    0x04: 1312,  # ML-DSA-44 (tz5, FIPS 204)
}

_ERC20_TRANSFER_SELECTOR = bytes.fromhex("a9059cbb")
_ERC20_APPROVE_SELECTOR = bytes.fromhex("095ea7b3")
_ERC20_INCREASE_ALLOWANCE_SELECTOR = bytes.fromhex("39509351")
_PERMIT2_ADDRESS = "0x000000000022d473030f116ddee9f6b43ac78ba3"
_PERMIT2_APPROVE_SELECTOR = bytes.fromhex("87517c45")
_NFT_SET_APPROVAL_FOR_ALL_SELECTOR = bytes.fromhex("a22cb465")
_UINT160_MAX = (1 << 160) - 1
_UINT48_MAX = (1 << 48) - 1

SOLANA_SYSTEM_PROGRAM = "11111111111111111111111111111111"
SOLANA_SPL_TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
SOLANA_SPL_TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"

_OFFCHAIN_KINDS: frozenset[str] = frozenset(
    {"arbitrary_payload", "eip712_typed_message", "eip712_permit"}
)


class DecodeError(ValueError):
    """Raised when raw transaction bytes are malformed, non-canonical, or unsupported."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class DecodedPayload:
    chain_family: ChainFamily
    kind: RequestKind
    chain_id: str | None = None
    source: str | None = None
    recipient: str | None = None
    contract: str | None = None
    value_units: int = 0
    spender: str | None = None
    grant_amount: int | None = None
    grant_unlimited: bool = False
    grant_revocation: bool = False
    grant_expiry: int | None = None
    eip7702_authorizations: tuple[tuple[int, str], ...] = ()
    solana_durable_nonce: bool = False
    solana_nonce_account: str | None = None
    solana_nonce_authority: str | None = None
    tezos_operation_kind: str | None = None
    tezos_tz4_proof: bytes | None = None
    decoded_entrypoint: str | None = None
    facts: tuple[tuple[str, str], ...] = ()  # decoded values with no SigningRequest field of their own


# ---------------------------------------------------------------------------
# Base58 / Base58Check encoding helpers
# ---------------------------------------------------------------------------


def b58encode(data: bytes) -> str:
    leading_zeros = 0
    for byte in data:
        if byte == 0:
            leading_zeros += 1
        else:
            break
    num = int.from_bytes(data, "big")
    chars: list[str] = []
    while num > 0:
        num, rem = divmod(num, 58)
        chars.append(_BASE58_ALPHABET[rem])
    return ("1" * leading_zeros) + "".join(reversed(chars))


def b58check_encode(prefix: bytes, payload: bytes) -> str:
    raw = prefix + payload
    checksum = hashlib.sha256(hashlib.sha256(raw).digest()).digest()[:4]
    return b58encode(raw + checksum)


# ---------------------------------------------------------------------------
# Canonical RLP encoder / decoder (EVM)
# ---------------------------------------------------------------------------


def _rlp_encode_length(length: int, offset: int) -> bytes:
    if length < 56:
        return bytes([offset + length])
    len_bytes = length.to_bytes((length.bit_length() + 7) // 8, "big")
    return bytes([offset + 55 + len(len_bytes)]) + len_bytes


def rlp_encode(item: bytes | list[Any]) -> bytes:
    if isinstance(item, bytes):
        if len(item) == 1 and item[0] < 0x80:
            return item
        return _rlp_encode_length(len(item), 0x80) + item
    body = b"".join(rlp_encode(elem) for elem in item)
    return _rlp_encode_length(len(body), 0xC0) + body


def rlp_int_bytes(value: int) -> bytes:
    if value < 0:
        raise DecodeError("rlp_negative_int")
    if value == 0:
        return b""
    return value.to_bytes((value.bit_length() + 7) // 8, "big")


def _rlp_decode_at(data: bytes, offset: int, depth: int = 0) -> tuple[bytes | list[Any], int]:
    if depth > 16:
        raise DecodeError("rlp_depth_exceeded")
    if offset >= len(data):
        raise DecodeError("rlp_truncated")
    prefix = data[offset]
    if prefix < 0x80:
        return data[offset : offset + 1], offset + 1
    if prefix <= 0xB7:
        length = prefix - 0x80
        start = offset + 1
        end = start + length
        if end > len(data):
            raise DecodeError("rlp_truncated")
        val = data[start:end]
        if length == 1 and val[0] < 0x80:
            raise DecodeError("rlp_noncanonical_single_byte")
        return val, end
    if prefix <= 0xBF:
        len_of_len = prefix - 0xB7
        start = offset + 1
        if start + len_of_len > len(data):
            raise DecodeError("rlp_truncated")
        len_bytes = data[start : start + len_of_len]
        if len_bytes[0] == 0:
            raise DecodeError("rlp_noncanonical_length")
        length = int.from_bytes(len_bytes, "big")
        if length < 56:
            raise DecodeError("rlp_noncanonical_length")
        val_start = start + len_of_len
        end = val_start + length
        if end > len(data):
            raise DecodeError("rlp_truncated")
        return data[val_start:end], end
    if prefix <= 0xF7:
        length = prefix - 0xC0
        start = offset + 1
        end = start + length
        if end > len(data):
            raise DecodeError("rlp_truncated")
        items: list[Any] = []
        pos = start
        while pos < end:
            elem, pos = _rlp_decode_at(data, pos, depth + 1)
            items.append(elem)
        if pos != end:
            raise DecodeError("rlp_list_length_mismatch")
        return items, end
    len_of_len = prefix - 0xF7
    start = offset + 1
    if start + len_of_len > len(data):
        raise DecodeError("rlp_truncated")
    len_bytes = data[start : start + len_of_len]
    if len_bytes[0] == 0:
        raise DecodeError("rlp_noncanonical_length")
    length = int.from_bytes(len_bytes, "big")
    if length < 56:
        raise DecodeError("rlp_noncanonical_length")
    val_start = start + len_of_len
    end = val_start + length
    if end > len(data):
        raise DecodeError("rlp_truncated")
    items = []
    pos = val_start
    while pos < end:
        elem, pos = _rlp_decode_at(data, pos, depth + 1)
        items.append(elem)
    if pos != end:
        raise DecodeError("rlp_list_length_mismatch")
    return items, end


def _rlp_decode_uint(raw: Any, max_bytes: int = 32) -> int:
    if not isinstance(raw, bytes):
        raise DecodeError("rlp_expected_bytes_for_uint")
    if len(raw) > max_bytes:
        raise DecodeError("rlp_uint_overflow")
    if raw and raw[0] == 0:
        raise DecodeError("rlp_noncanonical_uint")
    return int.from_bytes(raw, "big") if raw else 0


def _rlp_decode_address(raw: Any, *, allow_empty: bool = False) -> str:
    if not isinstance(raw, bytes):
        raise DecodeError("rlp_expected_bytes_for_address")
    if allow_empty and len(raw) == 0:
        return ""
    if len(raw) != 20:
        raise DecodeError("evm_invalid_address_length")
    return "0x" + raw.hex()


def _decode_abi_address_word(word: bytes) -> str:
    if len(word) != 32:
        raise DecodeError("evm_abi_word_truncated")
    if any(b != 0 for b in word[:12]):
        raise DecodeError("evm_abi_noncanonical_address_padding")
    return "0x" + word[12:].hex()


def _decode_evm_calldata(to_addr: str, value: int, calldata: bytes) -> dict[str, Any]:
    if len(calldata) == 0:
        return {
            "kind": "native_transfer",
            "recipient": to_addr,
            "value_units": value,
        }
    selector = calldata[:4]
    if selector == _ERC20_TRANSFER_SELECTOR:
        if len(calldata) != 68:
            raise DecodeError("evm_erc20_transfer_invalid_length")
        if value != 0:
            raise DecodeError("evm_erc20_transfer_nonzero_native_value")
        recipient = _decode_abi_address_word(calldata[4:36])
        amount = int.from_bytes(calldata[36:68], "big")
        return {
            "kind": "token_transfer",
            "recipient": recipient,
            "contract": to_addr,
            "value_units": amount,
        }
    if selector == _ERC20_APPROVE_SELECTOR:
        if len(calldata) != 68:
            raise DecodeError("evm_erc20_approve_invalid_length")
        if value != 0:
            raise DecodeError("evm_erc20_approve_nonzero_native_value")
        spender = _decode_abi_address_word(calldata[4:36])
        amount = int.from_bytes(calldata[36:68], "big")
        return {
            "kind": "erc20_approve",
            "contract": to_addr,
            "spender": spender,
            "grant_amount": amount,
            "grant_unlimited": amount >= EVM_UNLIMITED_THRESHOLD,
            # ERC-721 approve(address,uint256) shares this selector: 0 may be token ID 0, not a revocation.
            "grant_revocation": False,
            "facts": (("amount_or_token_id", str(amount)),),
        }
    if selector == _ERC20_INCREASE_ALLOWANCE_SELECTOR:
        if len(calldata) != 68:
            raise DecodeError("evm_erc20_increase_allowance_invalid_length")
        if value != 0:
            raise DecodeError("evm_erc20_increase_allowance_nonzero_native_value")
        spender = _decode_abi_address_word(calldata[4:36])
        amount = int.from_bytes(calldata[36:68], "big")
        return {
            "kind": "erc20_approve",
            "contract": to_addr,
            "spender": spender,
            "grant_amount": amount,
            "grant_unlimited": amount >= EVM_UNLIMITED_THRESHOLD,
            "grant_revocation": False,
            "facts": (("added_to_current_allowance", str(amount)),),
        }
    # On any other contract this selector can mean anything, so it stays an unknown call.
    if selector == _PERMIT2_APPROVE_SELECTOR and to_addr == _PERMIT2_ADDRESS:
        if len(calldata) != 132:
            raise DecodeError("evm_permit2_approve_invalid_length")
        if value != 0:
            raise DecodeError("evm_permit2_approve_nonzero_native_value")
        token = _decode_abi_address_word(calldata[4:36])
        spender = _decode_abi_address_word(calldata[36:68])
        amount = int.from_bytes(calldata[68:100], "big")
        expiration = int.from_bytes(calldata[100:132], "big")
        if amount > _UINT160_MAX:
            raise DecodeError("evm_permit2_approve_amount_overflow")
        if expiration > _UINT48_MAX:
            raise DecodeError("evm_permit2_approve_expiration_overflow")
        return {
            "kind": "erc20_approve",
            "contract": token,
            "spender": spender,
            "grant_amount": amount,
            "grant_unlimited": amount >= _UINT160_MAX or amount >= EVM_UNLIMITED_THRESHOLD,
            "grant_revocation": amount == 0,
            "grant_expiry": expiration,
        }
    if selector == _NFT_SET_APPROVAL_FOR_ALL_SELECTOR:
        if len(calldata) != 68:
            raise DecodeError("evm_set_approval_for_all_invalid_length")
        if value != 0:
            raise DecodeError("evm_set_approval_for_all_nonzero_native_value")
        operator = _decode_abi_address_word(calldata[4:36])
        approved_word = int.from_bytes(calldata[36:68], "big")
        if approved_word not in (0, 1):
            raise DecodeError("evm_abi_noncanonical_bool")
        approved = approved_word == 1
        return {
            "kind": "nft_approval",
            "contract": to_addr,
            "spender": operator,
            "grant_unlimited": approved,
            "grant_revocation": not approved,
        }
    return {
        "kind": "unknown_contract_call",
        "recipient": to_addr,
        "value_units": value,
        "decoded_entrypoint": "0x" + selector.hex(),
        "facts": (("calldata", "0x" + calldata.hex()),),
    }


def decode_evm_unsigned_tx(payload: bytes) -> DecodedPayload:
    """Strictly decode an unsigned EIP-1559 (0x02) or EIP-7702 (0x04) transaction envelope."""
    if len(payload) < 2:
        raise DecodeError("evm_tx_truncated")
    tx_type = payload[0]
    if tx_type not in (0x02, 0x04):
        raise DecodeError("evm_unsupported_tx_type")
    decoded, end = _rlp_decode_at(payload, 1)
    if end != len(payload):
        raise DecodeError("evm_tx_trailing_bytes")
    if not isinstance(decoded, list):
        raise DecodeError("evm_tx_expected_rlp_list")
    if rlp_encode(decoded) != payload[1:]:
        raise DecodeError("evm_tx_noncanonical_rlp")

    expected_len = 9 if tx_type == 0x02 else 10
    if len(decoded) != expected_len:
        raise DecodeError("evm_tx_unexpected_field_count")

    chain_id = _rlp_decode_uint(decoded[0], max_bytes=8)
    _nonce = _rlp_decode_uint(decoded[1], max_bytes=8)
    max_priority_fee = _rlp_decode_uint(decoded[2], max_bytes=32)
    max_fee = _rlp_decode_uint(decoded[3], max_bytes=32)
    gas_limit = _rlp_decode_uint(decoded[4], max_bytes=8)
    to_addr = _rlp_decode_address(decoded[5], allow_empty=False)
    value = _rlp_decode_uint(decoded[6], max_bytes=32)
    calldata = decoded[7]
    access_list = decoded[8]

    if not isinstance(calldata, bytes):
        raise DecodeError("evm_tx_invalid_data_field")
    if not isinstance(access_list, list):
        raise DecodeError("evm_tx_invalid_access_list")
    if max_fee == 0 or max_priority_fee > max_fee or gas_limit == 0:
        raise DecodeError("evm_tx_invalid_fee_or_gas")

    call_fields = _decode_evm_calldata(to_addr, value, calldata)
    facts: tuple[tuple[str, str], ...] = (
        ("max_fee_wei", str(gas_limit * max_fee)),
        ("access_list_entries", str(len(access_list))),
        *((("token_contract", call_fields["contract"]),) if "contract" in call_fields else ()),
        *call_fields.get("facts", ()),
    )

    if tx_type == 0x04:
        auth_list_raw = decoded[9]
        if not isinstance(auth_list_raw, list) or not auth_list_raw:
            raise DecodeError("evm_7702_empty_authorization_list")
        auths: list[tuple[int, str]] = []
        for entry in auth_list_raw:
            if not isinstance(entry, list) or len(entry) != 6:
                raise DecodeError("evm_7702_invalid_authorization_tuple")
            auth_chain = _rlp_decode_uint(entry[0], max_bytes=8)
            delegate = _rlp_decode_address(entry[1], allow_empty=False)
            _auth_nonce = _rlp_decode_uint(entry[2], max_bytes=8)
            y_parity = _rlp_decode_uint(entry[3], max_bytes=1)
            sig_r = _rlp_decode_uint(entry[4], max_bytes=32)
            sig_s = _rlp_decode_uint(entry[5], max_bytes=32)
            if y_parity > 1 or sig_r == 0 or sig_s == 0:
                raise DecodeError("evm_7702_invalid_authorization_signature")
            auths.append((auth_chain, delegate))
        kind: RequestKind = call_fields["kind"]
        if kind == "native_transfer" and value == 0:
            kind = "eip7702_authorization"
        return DecodedPayload(
            chain_family="evm",
            kind=kind,
            chain_id=str(chain_id),
            recipient=call_fields.get("recipient"),
            contract=call_fields.get("contract"),
            value_units=int(call_fields.get("value_units", 0)),
            spender=call_fields.get("spender"),
            grant_amount=call_fields.get("grant_amount"),
            grant_unlimited=bool(call_fields.get("grant_unlimited", False)),
            grant_revocation=bool(call_fields.get("grant_revocation", False)),
            grant_expiry=call_fields.get("grant_expiry"),
            eip7702_authorizations=tuple(auths),
            decoded_entrypoint=call_fields.get("decoded_entrypoint"),
            facts=facts,
        )

    return DecodedPayload(
        chain_family="evm",
        kind=call_fields["kind"],
        chain_id=str(chain_id),
        recipient=call_fields.get("recipient"),
        contract=call_fields.get("contract"),
        value_units=int(call_fields.get("value_units", 0)),
        spender=call_fields.get("spender"),
        grant_amount=call_fields.get("grant_amount"),
        grant_unlimited=bool(call_fields.get("grant_unlimited", False)),
        grant_revocation=bool(call_fields.get("grant_revocation", False)),
        grant_expiry=call_fields.get("grant_expiry"),
        decoded_entrypoint=call_fields.get("decoded_entrypoint"),
        facts=facts,
    )


def encode_erc20_transfer_calldata(recipient: str, amount: int) -> bytes:
    addr = bytes.fromhex(recipient.removeprefix("0x"))
    if len(addr) != 20:
        raise ValueError("recipient must be 20 bytes")
    return _ERC20_TRANSFER_SELECTOR + (b"\x00" * 12) + addr + amount.to_bytes(32, "big")


def encode_erc20_approve_calldata(spender: str, amount: int) -> bytes:
    addr = bytes.fromhex(spender.removeprefix("0x"))
    if len(addr) != 20:
        raise ValueError("spender must be 20 bytes")
    return _ERC20_APPROVE_SELECTOR + (b"\x00" * 12) + addr + amount.to_bytes(32, "big")


def encode_set_approval_for_all_calldata(operator: str, approved: bool) -> bytes:
    addr = bytes.fromhex(operator.removeprefix("0x"))
    if len(addr) != 20:
        raise ValueError("operator must be 20 bytes")
    return _NFT_SET_APPROVAL_FOR_ALL_SELECTOR + (b"\x00" * 12) + addr + (1 if approved else 0).to_bytes(32, "big")


def encode_evm_eip1559_tx(
    *,
    chain_id: int,
    nonce: int,
    max_priority_fee: int,
    max_fee: int,
    gas_limit: int,
    to: str,
    value: int,
    data: bytes = b"",
) -> bytes:
    to_bytes = bytes.fromhex(to.removeprefix("0x"))
    if len(to_bytes) != 20:
        raise ValueError("to must be 20 bytes")
    fields: list[Any] = [
        rlp_int_bytes(chain_id),
        rlp_int_bytes(nonce),
        rlp_int_bytes(max_priority_fee),
        rlp_int_bytes(max_fee),
        rlp_int_bytes(gas_limit),
        to_bytes,
        rlp_int_bytes(value),
        data,
        [],
    ]
    return b"\x02" + rlp_encode(fields)


def encode_evm_eip7702_tx(
    *,
    chain_id: int,
    nonce: int,
    max_priority_fee: int,
    max_fee: int,
    gas_limit: int,
    to: str,
    value: int,
    authorizations: list[tuple[int, str, int] | tuple[int, str, int, int, int, int]],
    data: bytes = b"",
) -> bytes:
    to_bytes = bytes.fromhex(to.removeprefix("0x"))
    if len(to_bytes) != 20:
        raise ValueError("to must be 20 bytes")
    auth_items: list[Any] = []
    for auth in authorizations:
        if len(auth) == 3:
            auth_chain, delegate, auth_nonce = auth
            y_parity, sig_r, sig_s = 0, 1, 1
        else:
            auth_chain, delegate, auth_nonce, y_parity, sig_r, sig_s = auth
        d_bytes = bytes.fromhex(delegate.removeprefix("0x"))
        if len(d_bytes) != 20:
            raise ValueError("delegate must be 20 bytes")
        auth_items.append(
            [
                rlp_int_bytes(auth_chain),
                d_bytes,
                rlp_int_bytes(auth_nonce),
                rlp_int_bytes(y_parity),
                rlp_int_bytes(sig_r),
                rlp_int_bytes(sig_s),
            ]
        )
    fields: list[Any] = [
        rlp_int_bytes(chain_id),
        rlp_int_bytes(nonce),
        rlp_int_bytes(max_priority_fee),
        rlp_int_bytes(max_fee),
        rlp_int_bytes(gas_limit),
        to_bytes,
        rlp_int_bytes(value),
        data,
        [],
        auth_items,
    ]
    return b"\x04" + rlp_encode(fields)


# ---------------------------------------------------------------------------
# Tezos U025 unsigned manager operation decoder
# ---------------------------------------------------------------------------


def _read_zarith_nat(data: bytes, offset: int) -> tuple[int, int]:
    value = 0
    shift = 0
    pos = offset
    while True:
        if pos >= len(data):
            raise DecodeError("tezos_zarith_truncated")
        byte = data[pos]
        pos += 1
        if shift > 0 and byte == 0:
            raise DecodeError("tezos_zarith_noncanonical")
        value |= (byte & 0x7F) << shift
        if (byte & 0x80) == 0:
            return value, pos
        shift += 7
        if shift > 256:
            raise DecodeError("tezos_zarith_overflow")


def _read_tezos_implicit(data: bytes, offset: int) -> tuple[str, int]:
    if offset + 21 > len(data):
        raise DecodeError("tezos_implicit_truncated")
    tag = data[offset]
    prefix = _TEZOS_IMPLICIT_PREFIXES.get(tag)
    if prefix is None:
        raise DecodeError("tezos_unknown_implicit_tag")
    pkh = data[offset + 1 : offset + 21]
    return b58check_encode(prefix, pkh), offset + 21


def _read_tezos_contract(data: bytes, offset: int) -> tuple[str, int]:
    if offset >= len(data):
        raise DecodeError("tezos_contract_truncated")
    kind_tag = data[offset]
    if kind_tag == 0x00:
        return _read_tezos_implicit(data, offset + 1)
    if kind_tag == 0x01:
        if offset + 22 > len(data):
            raise DecodeError("tezos_kt1_truncated")
        if data[offset + 21] != 0x00:
            raise DecodeError("tezos_kt1_nonzero_padding")
        return b58check_encode(_TEZOS_KT1_PREFIX, data[offset + 1 : offset + 21]), offset + 22
    raise DecodeError("tezos_unknown_contract_tag")


def _read_tezos_entrypoint(data: bytes, offset: int) -> tuple[str, int]:
    if offset >= len(data):
        raise DecodeError("tezos_entrypoint_truncated")
    tag = data[offset]
    named = {0x00: "default", 0x01: "root", 0x02: "do", 0x03: "set_delegate", 0x04: "remove_delegate"}
    if tag in named:
        return named[tag], offset + 1
    if tag == 0xFF:
        if offset + 2 > len(data):
            raise DecodeError("tezos_entrypoint_truncated")
        name_len = data[offset + 1]
        end = offset + 2 + name_len
        if end > len(data):
            raise DecodeError("tezos_entrypoint_truncated")
        try:
            name = data[offset + 2 : end].decode("ascii")
        except UnicodeDecodeError as exc:
            raise DecodeError("tezos_entrypoint_non_ascii") from exc
        return name, end
    raise DecodeError("tezos_unknown_entrypoint_tag")


def _decode_micheline_address(data: bytes, pos: int) -> tuple[str, int]:
    """Decode a Micheline address encoded as Bytes (0x0a, 22-byte contract) or String (0x01)."""
    if pos >= len(data):
        raise DecodeError("tezos_fa2_undecodable_operator")
    tag = data[pos]
    pos += 1
    if pos + 4 > len(data):
        raise DecodeError("tezos_fa2_undecodable_operator")
    length = struct.unpack(">I", data[pos : pos + 4])[0]
    pos += 4
    if pos + length > len(data):
        raise DecodeError("tezos_fa2_undecodable_operator")
    raw = data[pos : pos + length]
    pos += length
    if tag == 0x0A:
        addr, end = _read_tezos_contract(raw, 0)
        if end != len(raw):
            raise DecodeError("tezos_fa2_undecodable_operator")
        return addr, pos
    if tag == 0x01:
        try:
            text = raw.decode("ascii")
        except UnicodeDecodeError as exc:
            raise DecodeError("tezos_fa2_undecodable_operator") from exc
        if not text.startswith(("tz1", "tz2", "tz3", "tz4", "tz5", "KT1")):
            raise DecodeError("tezos_fa2_undecodable_operator")
        return text, pos
    raise DecodeError("tezos_fa2_undecodable_operator")


def _read_micheline_nat(data: bytes, pos: int) -> tuple[int, int]:
    if pos >= len(data) or data[pos] != 0x00:
        raise DecodeError("tezos_fa2_undecodable_operator")
    pos += 1
    if pos >= len(data):
        raise DecodeError("tezos_fa2_undecodable_operator")
    first = data[pos]
    pos += 1
    if first & 0x40:  # sign bit: a token ID cannot be negative
        raise DecodeError("tezos_fa2_undecodable_operator")
    value = first & 0x3F
    if first & 0x80:
        rest, pos = _read_zarith_nat(data, pos)
        value |= rest << 6
    return value, pos


def _decode_tezos_fa2_update_operators(param_bytes: bytes) -> tuple[str, str, int, bool]:
    """Decode a single-item FA2 update_operators Micheline sequence -> (owner, operator, token_id, is_add)."""
    if len(param_bytes) < 5 or param_bytes[0] != 0x02:
        raise DecodeError("tezos_fa2_undecodable_operator")
    seq_len = struct.unpack(">I", param_bytes[1:5])[0]
    if 5 + seq_len != len(param_bytes) or seq_len < 2:
        raise DecodeError("tezos_fa2_undecodable_operator")
    pos = 5
    # Prim 1-arg no annot (0x05): Left (0x05) = add_operator, Right (0x08) = remove_operator
    if param_bytes[pos] != 0x05:
        raise DecodeError("tezos_fa2_undecodable_operator")
    prim = param_bytes[pos + 1]
    if prim == 0x05:
        is_add = True
    elif prim == 0x08:
        is_add = False
    else:
        raise DecodeError("tezos_fa2_undecodable_operator")
    pos += 2
    # Pair(owner, Pair(operator, token_id)): Prim 2-args no annot (0x07), Pair (0x07)
    if pos + 2 > len(param_bytes) or param_bytes[pos] != 0x07 or param_bytes[pos + 1] != 0x07:
        raise DecodeError("tezos_fa2_undecodable_operator")
    pos += 2
    owner, pos = _decode_micheline_address(param_bytes, pos)
    if pos + 2 > len(param_bytes) or param_bytes[pos] != 0x07 or param_bytes[pos + 1] != 0x07:
        raise DecodeError("tezos_fa2_undecodable_operator")
    pos += 2
    operator, pos = _decode_micheline_address(param_bytes, pos)
    token_id, pos = _read_micheline_nat(param_bytes, pos)
    if pos != len(param_bytes):
        raise DecodeError("tezos_fa2_undecodable_operator")
    return owner, operator, token_id, is_add


def _tezos_costs(fee: int, gas_limit: int, storage_limit: int) -> tuple[tuple[str, str], ...]:
    # The protocol burns cost_per_byte for new storage on top of the fee, up to the storage limit.
    return (
        ("fee_mutez", str(fee)),
        ("gas_limit", str(gas_limit)),
        ("storage_limit", str(storage_limit)),
        ("max_cost_mutez", str(fee + storage_limit * TEZOS_COST_PER_BYTE_MUTEZ)),
    )


def decode_tezos_unsigned_op(payload: bytes) -> DecodedPayload:
    """Strictly decode a single unsigned Tezos manager operation (branch + op)."""
    if len(payload) < 33:
        raise DecodeError("tezos_op_truncated")
    pos = 32  # 32-byte branch
    op_tag = payload[pos]
    pos += 1

    if op_tag == 0x6C:  # transaction (108)
        source, pos = _read_tezos_implicit(payload, pos)
        fee, pos = _read_zarith_nat(payload, pos)
        _counter, pos = _read_zarith_nat(payload, pos)
        gas_limit, pos = _read_zarith_nat(payload, pos)
        storage_limit, pos = _read_zarith_nat(payload, pos)
        costs = _tezos_costs(fee, gas_limit, storage_limit)
        amount, pos = _read_zarith_nat(payload, pos)
        destination, pos = _read_tezos_contract(payload, pos)
        if pos >= len(payload):
            raise DecodeError("tezos_parameters_flag_truncated")
        has_params = payload[pos]
        pos += 1
        if has_params == 0x00:
            if pos != len(payload):
                raise DecodeError("tezos_op_trailing_bytes")
            return DecodedPayload(
                chain_family="tezos",
                kind="native_transfer",
                source=source,
                recipient=destination,
                value_units=amount,
                tezos_operation_kind="transaction",
                facts=costs,
            )
        if has_params == 0xFF:
            entrypoint, pos = _read_tezos_entrypoint(payload, pos)
            if pos + 4 > len(payload):
                raise DecodeError("tezos_parameters_length_truncated")
            param_len = struct.unpack(">I", payload[pos : pos + 4])[0]
            pos += 4
            if pos + param_len != len(payload):
                raise DecodeError("tezos_parameters_length_mismatch")
            param_bytes = payload[pos : pos + param_len]
            if entrypoint == "update_operators":
                owner, operator, token_id, is_add = _decode_tezos_fa2_update_operators(param_bytes)
                if owner != source:
                    raise DecodeError("tezos_fa2_owner_not_source")
                return DecodedPayload(
                    chain_family="tezos",
                    kind="fa2_update_operators",
                    source=source,
                    contract=destination,
                    spender=operator,
                    value_units=amount,
                    grant_unlimited=is_add,
                    grant_revocation=not is_add,
                    tezos_operation_kind="transaction",
                    decoded_entrypoint=entrypoint,
                    facts=(*costs, ("token_contract", destination), ("token_id", str(token_id))),
                )
            return DecodedPayload(
                chain_family="tezos",
                kind="unknown_contract_call",
                source=source,
                recipient=destination,
                value_units=amount,
                tezos_operation_kind="transaction",
                decoded_entrypoint=entrypoint,
                facts=(*costs, ("parameters", "0x" + param_bytes.hex())),
            )
        raise DecodeError("tezos_invalid_parameters_flag")

    if op_tag == 0x6B:  # reveal (107)
        source, pos = _read_tezos_implicit(payload, pos)
        fee, pos = _read_zarith_nat(payload, pos)
        _counter, pos = _read_zarith_nat(payload, pos)
        gas_limit, pos = _read_zarith_nat(payload, pos)
        storage_limit, pos = _read_zarith_nat(payload, pos)
        costs = _tezos_costs(fee, gas_limit, storage_limit)
        if pos >= len(payload):
            raise DecodeError("tezos_reveal_pk_truncated")
        pk_tag = payload[pos]
        pk_len = _TEZOS_PUBKEY_LENGTHS.get(pk_tag)
        if pk_len is None:
            raise DecodeError("tezos_unknown_pubkey_tag")
        pos += 1
        if pos + pk_len > len(payload):
            raise DecodeError("tezos_reveal_pk_truncated")
        public_key = payload[pos - 1 : pos + pk_len].hex()
        pos += pk_len
        proof: bytes | None = None
        if pos < len(payload):
            proof_flag = payload[pos]
            pos += 1
            if proof_flag == 0x00:
                pass
            elif proof_flag == 0xFF:
                if pos + 4 > len(payload):
                    raise DecodeError("tezos_reveal_proof_len_truncated")
                proof_len = struct.unpack(">I", payload[pos : pos + 4])[0]
                pos += 4
                if pos + proof_len > len(payload):
                    raise DecodeError("tezos_reveal_proof_truncated")
                proof = payload[pos : pos + proof_len]
                pos += proof_len
            else:
                raise DecodeError("tezos_invalid_proof_flag")
        if pos != len(payload):
            raise DecodeError("tezos_op_trailing_bytes")
        return DecodedPayload(
            chain_family="tezos",
            kind="tezos_reveal",
            source=source,
            tezos_operation_kind="reveal",
            tezos_tz4_proof=proof,
            facts=(*costs, ("tagged_public_key", public_key)),
        )

    if op_tag == 0x6E:  # delegation (110)
        source, pos = _read_tezos_implicit(payload, pos)
        fee, pos = _read_zarith_nat(payload, pos)
        _counter, pos = _read_zarith_nat(payload, pos)
        gas_limit, pos = _read_zarith_nat(payload, pos)
        storage_limit, pos = _read_zarith_nat(payload, pos)
        costs = _tezos_costs(fee, gas_limit, storage_limit)
        if pos >= len(payload):
            raise DecodeError("tezos_delegate_flag_truncated")
        has_delegate = payload[pos]
        pos += 1
        delegate: str | None = None
        if has_delegate == 0xFF:
            delegate, pos = _read_tezos_implicit(payload, pos)
        elif has_delegate != 0x00:
            raise DecodeError("tezos_invalid_delegate_flag")
        if pos != len(payload):
            raise DecodeError("tezos_op_trailing_bytes")
        return DecodedPayload(
            chain_family="tezos",
            kind="tezos_delegation",
            source=source,
            spender=delegate,
            grant_revocation=(delegate is None),
            tezos_operation_kind="delegation",
            facts=costs,
        )

    raise DecodeError("tezos_unsupported_op_tag")


# ---------------------------------------------------------------------------
# Solana legacy / v0 transaction message decoder
# ---------------------------------------------------------------------------


def _read_compact_u16(data: bytes, offset: int) -> tuple[int, int]:
    val = 0
    shift = 0
    pos = offset
    for idx in range(3):
        if pos >= len(data):
            raise DecodeError("solana_compact_u16_truncated")
        byte = data[pos]
        pos += 1
        if idx > 0 and byte == 0:
            raise DecodeError("solana_compact_u16_noncanonical")
        if idx == 2 and (byte & 0xFC) != 0:
            raise DecodeError("solana_compact_u16_overflow")
        val |= (byte & 0x7F) << shift
        if (byte & 0x80) == 0:
            return val, pos
        shift += 7
    raise DecodeError("solana_compact_u16_overflow")


def encode_compact_u16(value: int) -> bytes:
    if not (0 <= value <= 0xFFFF):
        raise ValueError("compact_u16 out of range")
    out = bytearray()
    rem = value
    while True:
        elem = rem & 0x7F
        rem >>= 7
        if rem == 0:
            out.append(elem)
            return bytes(out)
        out.append(elem | 0x80)


def decode_solana_message(payload: bytes) -> DecodedPayload:
    """Strictly decode a Solana legacy or versioned v0 transaction message."""
    if len(payload) < 4:
        raise DecodeError("solana_msg_truncated")
    pos = 0
    is_v0 = False
    if payload[0] & 0x80:
        if payload[0] != 0x80:
            raise DecodeError("solana_unsupported_message_version")
        is_v0 = True
        pos = 1

    if pos + 3 > len(payload):
        raise DecodeError("solana_header_truncated")
    num_req_sigs = payload[pos]
    pos += 3
    if num_req_sigs == 0:
        raise DecodeError("solana_zero_required_signers")

    num_keys, pos = _read_compact_u16(payload, pos)
    if num_keys < num_req_sigs:
        raise DecodeError("solana_too_few_account_keys")
    if pos + num_keys * 32 > len(payload):
        raise DecodeError("solana_account_keys_truncated")
    account_keys: list[str] = []
    for _ in range(num_keys):
        account_keys.append(b58encode(payload[pos : pos + 32]))
        pos += 32

    if pos + 32 > len(payload):
        raise DecodeError("solana_blockhash_truncated")
    pos += 32  # recent_blockhash

    num_ixs, pos = _read_compact_u16(payload, pos)
    if num_ixs == 0:
        raise DecodeError("solana_empty_instructions")

    instructions: list[tuple[str, list[str], bytes]] = []
    for _ in range(num_ixs):
        if pos >= len(payload):
            raise DecodeError("solana_ix_truncated")
        prog_idx = payload[pos]
        pos += 1
        if prog_idx >= num_keys:
            raise DecodeError("solana_ix_program_index_oob")
        num_acct_idxs, pos = _read_compact_u16(payload, pos)
        if pos + num_acct_idxs > len(payload):
            raise DecodeError("solana_ix_accounts_truncated")
        ix_accounts: list[str] = []
        for idx in payload[pos : pos + num_acct_idxs]:
            if idx >= num_keys:
                raise DecodeError("solana_ix_account_index_oob")
            ix_accounts.append(account_keys[idx])
        pos += num_acct_idxs
        data_len, pos = _read_compact_u16(payload, pos)
        if pos + data_len > len(payload):
            raise DecodeError("solana_ix_data_truncated")
        ix_data = payload[pos : pos + data_len]
        pos += data_len
        instructions.append((account_keys[prog_idx], ix_accounts, ix_data))

    if is_v0:
        num_lookups, pos = _read_compact_u16(payload, pos)
        for _ in range(num_lookups):
            if pos + 32 > len(payload):
                raise DecodeError("solana_lookup_table_truncated")
            pos += 32
            w_len, pos = _read_compact_u16(payload, pos)
            if pos + w_len > len(payload):
                raise DecodeError("solana_lookup_writable_truncated")
            pos += w_len
            r_len, pos = _read_compact_u16(payload, pos)
            if pos + r_len > len(payload):
                raise DecodeError("solana_lookup_readonly_truncated")
            pos += r_len

    if pos != len(payload):
        raise DecodeError("solana_msg_trailing_bytes")

    fee_payer = account_keys[0]
    durable_nonce = False
    nonce_account: str | None = None
    nonce_authority: str | None = None
    action: dict[str, Any] | None = None

    for ix_idx, (prog_id, ix_accounts, ix_data) in enumerate(instructions):
        if prog_id == SOLANA_SYSTEM_PROGRAM and len(ix_data) == 4 and struct.unpack("<I", ix_data)[0] == 4:
            if ix_idx != 0 or durable_nonce:
                raise DecodeError("solana_invalid_durable_nonce_position")
            if len(ix_accounts) < 3:
                raise DecodeError("solana_advance_nonce_missing_accounts")
            durable_nonce = True
            nonce_account = ix_accounts[0]
            nonce_authority = ix_accounts[2]
            continue

        if action is not None:
            raise DecodeError("solana_multiple_action_instructions")

        if prog_id == SOLANA_SYSTEM_PROGRAM and len(ix_data) == 12 and struct.unpack("<I", ix_data[:4])[0] == 2:
            if len(ix_accounts) < 2:
                raise DecodeError("solana_transfer_missing_accounts")
            lamports = struct.unpack("<Q", ix_data[4:12])[0]
            action = {
                "kind": "native_transfer",
                "source": ix_accounts[0],
                "recipient": ix_accounts[1],
                "value_units": lamports,
            }
        elif prog_id in (SOLANA_SPL_TOKEN_PROGRAM, SOLANA_SPL_TOKEN_2022_PROGRAM) and len(ix_data) == 9 and ix_data[0] == 4:
            if len(ix_accounts) < 3:
                raise DecodeError("solana_spl_approve_missing_accounts")
            amount = struct.unpack("<Q", ix_data[1:9])[0]
            action = {
                "kind": "spl_approve",
                "source": ix_accounts[2],
                "spender": ix_accounts[1],
                "grant_amount": amount,
                "grant_unlimited": amount == SPL_U64_MAX,
                "grant_revocation": amount == 0,
                "facts": (("token_program", prog_id), ("token_account", ix_accounts[0])),
            }
        elif prog_id in (SOLANA_SPL_TOKEN_PROGRAM, SOLANA_SPL_TOKEN_2022_PROGRAM) and len(ix_data) == 10 and ix_data[0] == 13:
            if len(ix_accounts) < 4:
                raise DecodeError("solana_spl_approve_checked_missing_accounts")
            amount = struct.unpack("<Q", ix_data[1:9])[0]
            action = {
                "kind": "spl_approve",
                "source": ix_accounts[3],
                "contract": ix_accounts[1],
                "spender": ix_accounts[2],
                "grant_amount": amount,
                "grant_unlimited": amount == SPL_U64_MAX,
                "grant_revocation": amount == 0,
                "facts": (
                    ("token_program", prog_id),
                    ("token_account", ix_accounts[0]),
                    ("token_contract", ix_accounts[1]),
                    ("decimals", str(ix_data[9])),
                ),
            }
        elif prog_id in (SOLANA_SPL_TOKEN_PROGRAM, SOLANA_SPL_TOKEN_2022_PROGRAM) and len(ix_data) >= 3 and ix_data[0] == 6:
            if len(ix_accounts) < 2:
                raise DecodeError("solana_spl_set_authority_missing_accounts")
            coption = ix_data[2]
            new_authority: str | None = None
            if coption == 0:
                if len(ix_data) != 3:
                    raise DecodeError("solana_spl_set_authority_trailing_bytes")
            elif coption == 1:
                if len(ix_data) != 35:
                    raise DecodeError("solana_spl_set_authority_invalid_length")
                new_authority = b58encode(ix_data[3:35])
            else:
                raise DecodeError("solana_spl_set_authority_invalid_coption")
            action = {
                "kind": "spl_set_authority",
                "source": ix_accounts[1],
                "spender": new_authority,
                "grant_unlimited": new_authority is not None,
                "grant_revocation": new_authority is None,
                "facts": (
                    ("token_program", prog_id),
                    ("token_account_or_mint", ix_accounts[0]),
                    ("authority_type", str(ix_data[1])),
                ),
            }
        elif prog_id in (SOLANA_SYSTEM_PROGRAM, SOLANA_SPL_TOKEN_PROGRAM, SOLANA_SPL_TOKEN_2022_PROGRAM):
            # Includes known instructions with trailing bytes, which the runtime ignores: they would
            # otherwise be reviewed as an unknown call that moves nothing.
            raise DecodeError("solana_unsupported_native_instruction")
        else:
            action = {
                "kind": "unknown_contract_call",
                "source": fee_payer,
                "recipient": prog_id,
                "value_units": 0,
                "facts": (
                    ("native_value", "not decoded"),
                    ("instruction_accounts", ",".join(ix_accounts)),
                    ("instruction_data", "0x" + ix_data.hex()),
                ),
            }

    if action is None:
        raise DecodeError("solana_no_action_instruction")

    return DecodedPayload(
        chain_family="solana",
        kind=action["kind"],
        source=action.get("source", fee_payer),
        recipient=action.get("recipient"),
        contract=action.get("contract"),
        value_units=int(action.get("value_units", 0)),
        spender=action.get("spender"),
        grant_amount=action.get("grant_amount"),
        grant_unlimited=bool(action.get("grant_unlimited", False)),
        grant_revocation=bool(action.get("grant_revocation", False)),
        solana_durable_nonce=durable_nonce,
        solana_nonce_account=nonce_account,
        solana_nonce_authority=nonce_authority,
        facts=(("fee_payer", fee_payer), ("required_signatures", str(num_req_sigs)), *action.get("facts", ())),
    )


def encode_solana_v0_message(
    *,
    account_keys: list[bytes],
    num_required_signatures: int,
    num_readonly_signed: int,
    num_readonly_unsigned: int,
    recent_blockhash: bytes,
    instructions: list[tuple[int, list[int], bytes]],
) -> bytes:
    if len(recent_blockhash) != 32:
        raise ValueError("recent_blockhash must be 32 bytes")
    for key in account_keys:
        if len(key) != 32:
            raise ValueError("each account key must be 32 bytes")
    parts = [
        bytes([0x80, num_required_signatures, num_readonly_signed, num_readonly_unsigned]),
        encode_compact_u16(len(account_keys)),
        b"".join(account_keys),
        recent_blockhash,
        encode_compact_u16(len(instructions)),
    ]
    for prog_idx, acct_idxs, ix_data in instructions:
        parts.append(bytes([prog_idx]))
        parts.append(encode_compact_u16(len(acct_idxs)))
        parts.append(bytes(acct_idxs))
        parts.append(encode_compact_u16(len(ix_data)))
        parts.append(ix_data)
    parts.append(encode_compact_u16(0))  # 0 address table lookups
    return b"".join(parts)


# ---------------------------------------------------------------------------
# Unified dispatch, request verification, and safe caller wrappers
# ---------------------------------------------------------------------------


def decode_chain_payload(chain_family: ChainFamily, payload_bytes: bytes) -> DecodedPayload:
    if chain_family == "evm":
        return decode_evm_unsigned_tx(payload_bytes)
    if chain_family == "tezos":
        return decode_tezos_unsigned_op(payload_bytes)
    if chain_family == "solana":
        return decode_solana_message(payload_bytes)
    raise DecodeError("unsupported_chain_family")


def _addr_equal(family: ChainFamily, a: str | None, b: str | None) -> bool:
    if a is None or b is None:
        return a is b
    if family == "evm":
        return a.lower() == b.lower()
    return a == b


def verify_request_matches_bytes(
    request: SigningRequest,
) -> tuple[bool, str, DecodedPayload | None]:
    """Verify every structured SigningRequest field matches the canonical decoding of payload_bytes."""
    if request.kind in _OFFCHAIN_KINDS:
        if not isinstance(request.payload_bytes, bytes) or len(request.payload_bytes) == 0:
            return False, "payload_decode_error:empty_offchain_payload", None
        if request.asset is not None or request.decoded_facts:
            return False, "payload_field_mismatch:onchain_fields_on_message", None
        if request.kind in ("eip712_typed_message", "eip712_permit"):
            # The signed digest depends on the EIP-712 `types`, which SigningRequest does not carry,
            # so nothing here can tie the displayed message to these bytes.
            return False, "payload_decode_error:eip712_not_decoded", None
        # arbitrary_payload: refuse any bytes that canonically decode as a transaction on this chain.
        try:
            decode_chain_payload(request.chain_family, request.payload_bytes)
        except DecodeError:
            return True, "ok", None
        return False, "payload_field_mismatch:disguised_transaction", None

    if not isinstance(request.payload_bytes, bytes):
        return False, "payload_decode_error:payload_not_bytes", None
    try:
        decoded = decode_chain_payload(request.chain_family, request.payload_bytes)
    except DecodeError as exc:
        return False, f"payload_decode_error:{exc.code}", None

    # Allow native_transfer <-> eip7702_authorization equivalence when 7702 auths are present on empty calldata.
    kind_matches = request.kind == decoded.kind or (
        request.chain_family == "evm"
        and bool(decoded.eip7702_authorizations)
        and {request.kind, decoded.kind} <= {"eip7702_authorization", "native_transfer"}
    )
    if not kind_matches:
        return False, f"payload_field_mismatch:kind(declared={request.kind},decoded={decoded.kind})", decoded

    if decoded.chain_id is not None and request.chain_id != decoded.chain_id:
        return False, "payload_field_mismatch:chain_id", decoded

    if decoded.source is not None and not _addr_equal(request.chain_family, request.account, decoded.source):
        return False, "payload_field_mismatch:account", decoded

    if not _addr_equal(request.chain_family, request.recipient, decoded.recipient):
        return False, "payload_field_mismatch:recipient", decoded

    if request.asset is not None:
        if not _addr_equal(request.chain_family, request.asset.contract, decoded.contract):
            return False, "payload_field_mismatch:asset_contract", decoded
        token_id = dict(decoded.facts).get("token_id")
        if request.asset.token_id not in (("", "0") if token_id is None else (token_id,)):
            return False, "payload_field_mismatch:asset_token_id", decoded

    if request.value_units != decoded.value_units:
        return False, "payload_field_mismatch:value_units", decoded

    if (decoded.spender is not None or request.spender is not None) and not _addr_equal(
        request.chain_family, request.spender, decoded.spender
    ):
        return False, "payload_field_mismatch:spender", decoded

    if (decoded.grant_amount is not None or request.grant_amount is not None) and (
        request.grant_amount != decoded.grant_amount
    ):
        return False, "payload_field_mismatch:grant_amount", decoded

    if request.grant_unlimited != decoded.grant_unlimited:
        return False, "payload_field_mismatch:grant_unlimited", decoded

    if request.grant_revocation != decoded.grant_revocation:
        return False, "payload_field_mismatch:grant_revocation", decoded

    req_auths = tuple((cid, addr.lower()) for cid, addr in request.eip7702_authorizations)
    dec_auths = tuple((cid, addr.lower()) for cid, addr in decoded.eip7702_authorizations)
    if req_auths != dec_auths:
        return False, "payload_field_mismatch:eip7702_authorizations", decoded

    if request.solana_durable_nonce != decoded.solana_durable_nonce:
        return False, "payload_field_mismatch:solana_durable_nonce", decoded
    if request.solana_durable_nonce:
        if request.solana_nonce_account != decoded.solana_nonce_account:
            return False, "payload_field_mismatch:solana_nonce_account", decoded
        if request.solana_nonce_authority != decoded.solana_nonce_authority:
            return False, "payload_field_mismatch:solana_nonce_authority", decoded

    if request.kind == "tezos_reveal" and request.tezos_tz4_proof != decoded.tezos_tz4_proof:
        return False, "payload_field_mismatch:tezos_tz4_proof", decoded

    for name, declared, actual in (
        ("grant_expiry", request.grant_expiry, decoded.grant_expiry),
        ("decoded_entrypoint", request.decoded_entrypoint, decoded.decoded_entrypoint),
        ("decoded_facts", request.decoded_facts, decoded.facts),
    ):
        if declared != actual:
            return False, f"payload_field_mismatch:{name}", decoded

    return True, "ok", decoded


def build_request_from_bytes(
    *,
    chain_family: ChainFamily,
    chain_id: str,
    account: str,
    payload_bytes: bytes,
    simulations: tuple[SimulationObservation, SimulationObservation] | None = None,
    asset: Asset | None = None,
    token_reads: tuple[Read, Read] | None = None,
    token_block: str = "",
    tezos_protocol_reads: tuple[TezosProtocolCapabilities, TezosProtocolCapabilities] | None = None,
    name_resolution_reads: tuple[NameResolutionRead, NameResolutionRead] | None = None,
    dapp_origin: str | None = None,
) -> SigningRequest:
    """Derive a SigningRequest strictly from canonical chain bytes."""
    decoded = decode_chain_payload(chain_family, payload_bytes)
    effective_chain_id = decoded.chain_id if decoded.chain_id is not None else chain_id
    effective_account = decoded.source if decoded.source is not None else account
    return SigningRequest(
        kind=decoded.kind,
        chain_family=chain_family,
        chain_id=effective_chain_id,
        account=effective_account,
        payload_bytes=payload_bytes,
        recipient=decoded.recipient,
        value_units=decoded.value_units,
        asset=asset,
        token_reads=token_reads,
        token_block=token_block,
        spender=decoded.spender,
        grant_amount=decoded.grant_amount,
        grant_unlimited=decoded.grant_unlimited,
        grant_revocation=decoded.grant_revocation,
        grant_expiry=decoded.grant_expiry,
        eip7702_authorizations=decoded.eip7702_authorizations,
        solana_durable_nonce=decoded.solana_durable_nonce,
        solana_nonce_account=decoded.solana_nonce_account,
        solana_nonce_authority=decoded.solana_nonce_authority,
        tezos_operation_kind=decoded.tezos_operation_kind,
        tezos_tz4_proof=decoded.tezos_tz4_proof,
        tezos_protocol_reads=tezos_protocol_reads,
        name_resolution_reads=name_resolution_reads,
        simulations=simulations,
        decoded_entrypoint=decoded.decoded_entrypoint,
        decoded_facts=decoded.facts,
        dapp_origin=dapp_origin,
    )


def evaluate_decoded_request(
    request: SigningRequest,
    context: ActiveContext,
    config: PolicyConfig,
    *,
    now: int,
    reviewed_at: int,
    expires_at: int,
) -> PolicyDecision:
    """Verify request fields against canonical payload_bytes before running policy evaluation."""
    ok, reason, _ = verify_request_matches_bytes(request)
    if not ok:
        return PolicyDecision("refuse", None, reason)
    return evaluate_request(
        request,
        context,
        config,
        now=now,
        reviewed_at=reviewed_at,
        expires_at=expires_at,
    )


def verify_decoded_approval(
    approval: ApprovalRecord,
    request: SigningRequest,
    current_context: ActiveContext,
    config: PolicyConfig,
    *,
    now: int,
    ios_confirmation: IosConfirmation | None = None,
) -> tuple[bool, str]:
    """Verify request fields against canonical payload_bytes before verifying approval binding."""
    ok, reason, _ = verify_request_matches_bytes(request)
    if not ok:
        return False, reason
    return verify_approval(
        approval,
        request,
        current_context,
        config,
        now=now,
        ios_confirmation=ios_confirmation,
    )
