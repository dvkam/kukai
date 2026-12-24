"""Independent pure-Python RLP/Keccak-256 and OpenSSL secp256k1 ECDSA verifier."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

EXIT_CHALLENGE_DOMAIN = b"kukai-exit-challenge-v1:secp256k1:"
SECP256K1_ORDER = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
SECP256K1_HALF_ORDER = SECP256K1_ORDER // 2
SECP256K1_FIELD = 2**256 - 2**32 - 977
SECP256K1_GENERATOR = (
    0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
    0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8,
)
SECP256K1_SPKI_PREFIX = bytes.fromhex("3056301006072a8648ce3d020106052b8104000a034200")

_KECCAK_RC = (
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
)
_KECCAK_ROT = (
    (0, 36, 3, 41, 18),
    (1, 44, 10, 45, 2),
    (62, 6, 43, 15, 61),
    (28, 55, 25, 21, 56),
    (27, 20, 39, 8, 14),
)
_MASK64 = (1 << 64) - 1


def _rotl64(value: int, shift: int) -> int:
    return ((value << shift) | (value >> (64 - shift))) & _MASK64


def keccak256(data: bytes) -> bytes:
    """Compute Ethereum Keccak-256 (original padding 0x01, rate 136 bytes)."""
    rate = 136
    padded = bytearray(data)
    padded.append(0x01)
    while len(padded) % rate != 0:
        padded.append(0x00)
    padded[-1] |= 0x80

    state = [[0] * 5 for _ in range(5)]
    for offset in range(0, len(padded), rate):
        block = padded[offset : offset + rate]
        for lane_index in range(rate // 8):
            lane = int.from_bytes(block[lane_index * 8 : (lane_index + 1) * 8], "little")
            state[lane_index % 5][lane_index // 5] ^= lane
        for rc in _KECCAK_RC:
            c = [state[x][0] ^ state[x][1] ^ state[x][2] ^ state[x][3] ^ state[x][4] for x in range(5)]
            d = [c[(x - 1) % 5] ^ _rotl64(c[(x + 1) % 5], 1) for x in range(5)]
            for x in range(5):
                for y in range(5):
                    state[x][y] ^= d[x]
            b = [[0] * 5 for _ in range(5)]
            for x in range(5):
                for y in range(5):
                    b[y][(2 * x + 3 * y) % 5] = _rotl64(state[x][y], _KECCAK_ROT[x][y])
            for x in range(5):
                for y in range(5):
                    state[x][y] = b[x][y] ^ ((~b[(x + 1) % 5][y] & _MASK64) & b[(x + 2) % 5][y])
            state[0][0] ^= rc

    out = bytearray()
    for lane_index in range(4):
        out.extend(state[lane_index % 5][lane_index // 5].to_bytes(8, "little"))
    return bytes(out)


def _rlp_encode_length(length: int, offset: int) -> bytes:
    if length < 56:
        return bytes([offset + length])
    encoded = length.to_bytes((length.bit_length() + 7) // 8, "big")
    return bytes([offset + 55 + len(encoded)]) + encoded


def rlp_encode(item: bytes | list[Any]) -> bytes:
    if isinstance(item, bytes):
        if len(item) == 1 and item[0] < 0x80:
            return item
        return _rlp_encode_length(len(item), 0x80) + item
    payload = b"".join(rlp_encode(child) for child in item)
    return _rlp_encode_length(len(payload), 0xC0) + payload


def _rlp_decode_at(data: bytes, pos: int) -> tuple[bytes | list[Any], int]:
    if pos >= len(data):
        raise ValueError("unexpected end of RLP input")
    prefix = data[pos]
    if prefix < 0x80:
        return data[pos : pos + 1], pos + 1
    if prefix <= 0xB7:
        length = prefix - 0x80
        end = pos + 1 + length
        if end > len(data):
            raise ValueError("truncated RLP short string")
        raw = data[pos + 1 : end]
        if length == 1 and raw[0] < 0x80:
            raise ValueError("non-canonical RLP single byte")
        return raw, end
    if prefix <= 0xBF:
        len_of_len = prefix - 0xB7
        start = pos + 1 + len_of_len
        if start > len(data) or data[pos + 1] == 0:
            raise ValueError("invalid RLP long string length")
        length = int.from_bytes(data[pos + 1 : start], "big")
        if length < 56 or start + length > len(data):
            raise ValueError("invalid RLP long string bounds")
        return data[start : start + length], start + length
    if prefix <= 0xF7:
        length = prefix - 0xC0
        cursor = pos + 1
        end = cursor + length
        if end > len(data):
            raise ValueError("truncated RLP short list")
    else:
        len_of_len = prefix - 0xF7
        cursor = pos + 1 + len_of_len
        if cursor > len(data) or data[pos + 1] == 0:
            raise ValueError("invalid RLP long list length")
        length = int.from_bytes(data[pos + 1 : cursor], "big")
        end = cursor + length
        if length < 56 or end > len(data):
            raise ValueError("invalid RLP long list bounds")
    items: list[Any] = []
    while cursor < end:
        child, cursor = _rlp_decode_at(data, cursor)
        items.append(child)
    if cursor != end:
        raise ValueError("RLP list item overflow")
    return items, end


def rlp_decode_exact(data: bytes) -> bytes | list[Any]:
    value, consumed = _rlp_decode_at(data, 0)
    if consumed != len(data):
        raise ValueError("trailing bytes after RLP item")
    return value


def _rlp_uint(raw: bytes) -> int:
    if raw and raw[0] == 0:
        raise ValueError("non-canonical RLP integer with leading zero")
    return int.from_bytes(raw, "big")


def _der_int(raw: bytes) -> bytes:
    trimmed = raw.lstrip(b"\x00") or b"\x00"
    if trimmed[0] & 0x80:
        trimmed = b"\x00" + trimmed
    return bytes([0x02, len(trimmed)]) + trimmed


def ecdsa_sig_to_der(r: bytes, s: bytes) -> bytes:
    if len(r) != 32 or len(s) != 32:
        raise ValueError("expected 32-byte r and s scalars")
    r_int = int.from_bytes(r, "big")
    s_int = int.from_bytes(s, "big")
    if not (0 < r_int < SECP256K1_ORDER):
        raise ValueError("signature r out of range")
    if not (0 < s_int <= SECP256K1_HALF_ORDER):
        raise ValueError("signature s is not low-S canonical")
    body = _der_int(r) + _der_int(s)
    return bytes([0x30, len(body)]) + body


def _point_add(left: tuple[int, int] | None, right: tuple[int, int] | None) -> tuple[int, int] | None:
    if left is None or right is None:
        return right if left is None else left
    (x1, y1), (x2, y2) = left, right
    if x1 == x2 and (y1 + y2) % SECP256K1_FIELD == 0:
        return None
    if left == right:
        slope = 3 * x1 * x1 * pow(2 * y1, -1, SECP256K1_FIELD)
    else:
        slope = (y2 - y1) * pow(x2 - x1, -1, SECP256K1_FIELD)
    x3 = (slope * slope - x1 - x2) % SECP256K1_FIELD
    return x3, (slope * (x1 - x3) - y1) % SECP256K1_FIELD


def _point_mul(scalar: int, point: tuple[int, int]) -> tuple[int, int] | None:
    result: tuple[int, int] | None = None
    addend: tuple[int, int] | None = point
    while scalar:
        if scalar & 1:
            result = _point_add(result, addend)
        addend = _point_add(addend, addend)
        scalar >>= 1
    return result


def recover_public(digest: bytes, r: int, s: int, y_parity: int) -> bytes:
    """Recover the uncompressed signer key an EVM node derives from (y_parity, r, s)."""
    y_squared = (pow(r, 3, SECP256K1_FIELD) + 7) % SECP256K1_FIELD
    y = pow(y_squared, (SECP256K1_FIELD + 1) // 4, SECP256K1_FIELD)
    if y * y % SECP256K1_FIELD != y_squared:
        raise ValueError("signature r is not a curve x-coordinate")
    if y & 1 != y_parity:
        y = SECP256K1_FIELD - y
    r_inverse = pow(r, -1, SECP256K1_ORDER)
    z = int.from_bytes(digest, "big")
    point = _point_add(
        _point_mul(s * r_inverse % SECP256K1_ORDER, (r, y)),
        _point_mul(-z * r_inverse % SECP256K1_ORDER, SECP256K1_GENERATOR),
    )
    if point is None:
        raise ValueError("signature recovers the point at infinity")
    return b"\x04" + point[0].to_bytes(32, "big") + point[1].to_bytes(32, "big")


def secp256k1_spki_der(uncompressed_public: bytes) -> bytes:
    if len(uncompressed_public) != 65 or uncompressed_public[0] != 0x04:
        raise ValueError("expected 65-byte uncompressed SEC1 secp256k1 public key")
    return SECP256K1_SPKI_PREFIX + uncompressed_public


def resolve_openssl() -> Path:
    found = shutil.which("openssl")
    if found is None:
        raise RuntimeError("openssl binary not found in PATH")
    return Path(found).resolve(strict=True)


def openssl_version(openssl: Path) -> str:
    result = subprocess.run([openssl, "version"], env={}, capture_output=True, text=True, check=True)
    return result.stdout.strip()


def _openssl_verify_raw(openssl: Path, spki_der: bytes, sig_der: bytes, digest: bytes) -> bool:
    if len(digest) != 32:
        raise ValueError("expected 32-byte digest")
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        pub_path = root / "pub.der"
        sig_path = root / "sig.der"
        dig_path = root / "digest.bin"
        pub_path.write_bytes(spki_der)
        sig_path.write_bytes(sig_der)
        dig_path.write_bytes(digest)
        result = subprocess.run(
            [
                openssl,
                "pkeyutl",
                "-verify",
                "-pubin",
                "-keyform",
                "DER",
                "-inkey",
                pub_path,
                "-sigfile",
                sig_path,
                "-in",
                dig_path,
            ],
            env={},
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0 and "Signature Verified Successfully" in result.stdout:
            return True
        if result.returncode == 1 and "Signature Verification Failure" in result.stdout + result.stderr:
            return False
        # An unreadable key or signature is not evidence that OpenSSL rejected the signature.
        raise RuntimeError(f"openssl pkeyutl gave no verdict (rc={result.returncode}): {result.stderr.strip()}")


def verify_keccak_vectors() -> None:
    empty_expected = bytes.fromhex("c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470")
    abc_expected = bytes.fromhex("4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45")
    if keccak256(b"") != empty_expected or keccak256(b"abc") != abc_expected:
        raise AssertionError("pure-Python Keccak-256 self-check failed")


def verify_account_from_public(public: bytes, expected_account: bytes) -> None:
    if len(public) != 65 or public[0] != 0x04:
        raise AssertionError("expected 65-byte uncompressed public key")
    if len(expected_account) != 20:
        raise AssertionError("expected 20-byte account")
    derived = keccak256(public[1:])[12:]
    if derived != expected_account:
        raise AssertionError("independent Keccak-256 address differs from pinned account")


def verify_eip1559_with_openssl(
    openssl: Path,
    envelope: bytes,
    public: bytes,
    expected_account: bytes,
    expected_chain_id: int,
    expected_nonce: int,
    wrong_public: bytes | None = None,
) -> None:
    verify_keccak_vectors()
    verify_account_from_public(public, expected_account)
    if not envelope or envelope[0] != 0x02:
        raise AssertionError("expected EIP-1559 type 0x02 envelope")
    decoded = rlp_decode_exact(envelope[1:])
    if not isinstance(decoded, list) or len(decoded) != 12:
        raise AssertionError("expected 12-element EIP-1559 RLP payload")
    for idx in (0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 11):
        if not isinstance(decoded[idx], bytes):
            raise TypeError(f"expected bytes at EIP-1559 field {idx}")
    if not isinstance(decoded[8], list) or decoded[8]:
        raise AssertionError("expected empty EIP-1559 access list")

    chain_id = _rlp_uint(decoded[0])
    nonce = _rlp_uint(decoded[1])
    max_priority_fee = _rlp_uint(decoded[2])
    max_fee = _rlp_uint(decoded[3])
    gas_limit = _rlp_uint(decoded[4])
    to_addr = decoded[5]
    value = _rlp_uint(decoded[6])
    calldata = decoded[7]
    y_parity = _rlp_uint(decoded[9])
    r = _rlp_uint(decoded[10])
    s = _rlp_uint(decoded[11])
    r_bytes = decoded[10].rjust(32, b"\x00")
    s_bytes = decoded[11].rjust(32, b"\x00")

    if (
        chain_id != expected_chain_id
        or nonce != expected_nonce
        or max_priority_fee != 1_000_000_000
        or max_fee != 2_000_000_000
        or gas_limit != 21_000
        or to_addr != bytes([0x11] * 20)
        or value != 1
        or calldata != b""
        or y_parity not in (0, 1)
    ):
        raise AssertionError("decoded EIP-1559 fields do not match fixture")

    preimage = b"\x02" + rlp_encode(decoded[:9])
    digest = keccak256(preimage)
    spki = secp256k1_spki_der(public)
    sig_der = ecdsa_sig_to_der(r_bytes, s_bytes)

    if not _openssl_verify_raw(openssl, spki, sig_der, digest):
        raise AssertionError("OpenSSL rejected valid EIP-1559 signature")
    # The envelope carries no sender. OpenSSL ignores y_parity, but a node derives the sender from it.
    if recover_public(digest, r, s, y_parity) != public:
        raise AssertionError("EIP-1559 y_parity recovers a different sender")

    tampered_digest = bytes([digest[0] ^ 1]) + digest[1:]
    if _openssl_verify_raw(openssl, spki, sig_der, tampered_digest):
        raise AssertionError("OpenSSL accepted tampered EIP-1559 digest")

    tampered_sig = ecdsa_sig_to_der(bytes([r_bytes[0] ^ 1]) + r_bytes[1:], s_bytes)
    if _openssl_verify_raw(openssl, spki, tampered_sig, digest):
        raise AssertionError("OpenSSL accepted tampered EIP-1559 signature")

    if wrong_public is not None and _openssl_verify_raw(openssl, secp256k1_spki_der(wrong_public), sig_der, digest):
        raise AssertionError("OpenSSL accepted EIP-1559 signature under wrong public key")


def verify_challenge_with_openssl(
    openssl: Path,
    signature_raw: bytes,
    challenge: bytes,
    public: bytes,
    expected_account: bytes,
    wrong_public: bytes | None = None,
) -> None:
    verify_keccak_vectors()
    verify_account_from_public(public, expected_account)
    if len(challenge) != 32:
        raise AssertionError("expected 32-byte challenge")
    if len(signature_raw) != 64:
        raise AssertionError("expected 64-byte raw ECDSA signature")

    message = EXIT_CHALLENGE_DOMAIN + expected_account + challenge
    digest = keccak256(message)
    spki = secp256k1_spki_der(public)
    sig_der = ecdsa_sig_to_der(signature_raw[:32], signature_raw[32:])

    if not _openssl_verify_raw(openssl, spki, sig_der, digest):
        raise AssertionError("OpenSSL rejected valid challenge signature")

    altered = bytes([challenge[0] ^ 1]) + challenge[1:]
    altered_digest = keccak256(EXIT_CHALLENGE_DOMAIN + expected_account + altered)
    if _openssl_verify_raw(openssl, spki, sig_der, altered_digest):
        raise AssertionError("OpenSSL accepted tampered challenge")

    if wrong_public is not None and _openssl_verify_raw(openssl, secp256k1_spki_der(wrong_public), sig_der, digest):
        raise AssertionError("OpenSSL accepted challenge signature under wrong public key")
