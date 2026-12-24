import importlib.util
import unittest
from pathlib import Path

EXPERIMENT = Path(__file__).resolve().parents[1] / "experiments/secp256k1-signing"
SCRIPT = EXPERIMENT / "exit/openssl_verify.py"
SPEC = importlib.util.spec_from_file_location("secp256k1_openssl_verify", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
verifier = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verifier)

# Signed with eth-account 0.14.0 for the synthetic private key 0x46 * 32. Nonce 47 gives a 31-byte r.
CHAIN, NONCE = 8453, 47
ACCOUNT = bytes.fromhex("9d8a62f656a8d1615c1294fd71e9cfb3e4855a4f")
PUBLIC = bytes.fromhex(
    "044bc2a31265153f07e70e0bab08724e6b85e217f8cd628ceb62974247bb493382"
    "ce28cab79ad7119ee1ad3ebcdb98a16805211530ecc6cfefa1b88e6dff99232a"
)
OTHER_PUBLIC = bytes.fromhex(
    "041492bc6a132ac91cb8b9f57d2b809dd2bdb8e1a294d3edbb6c6f7fc03bf11cac"
    "2bbae5c94f24808cf86f12c90cedf64403854d82c469eb15635f1d87ea623dca"
)
ENVELOPE = bytes.fromhex(
    "02f86b8221052f843b9aca0084773594008252089411111111111111111111111111111111111111110180c0"
    "019f260c904312348199f667610cff8668d0d258ccd8607b6b9535513780e25837"
    "a008ab87609e0bf8240710531eabd75633c15bff900bb6b695ae183bf44b833912"
)
Y_PARITY, R = 9, 10


def edited(index: int, value: bytes) -> bytes:
    fields = verifier.rlp_decode_exact(ENVELOPE[1:])
    fields[index] = value
    return b"\x02" + verifier.rlp_encode(fields)


class OpensslVerifyTest(unittest.TestCase):
    def verify(self, envelope: bytes, wrong_public: bytes = OTHER_PUBLIC) -> None:
        verifier.verify_eip1559_with_openssl(
            verifier.resolve_openssl(), envelope, PUBLIC, ACCOUNT, CHAIN, NONCE, wrong_public=wrong_public
        )

    def test_accepts_independently_signed_envelope(self) -> None:
        self.verify(ENVELOPE)

    def test_rejects_parity_that_recovers_another_sender(self) -> None:
        with self.assertRaisesRegex(AssertionError, "recovers a different sender"):
            self.verify(edited(Y_PARITY, b""))

    def test_rejects_non_canonical_signature_scalar(self) -> None:
        fields = verifier.rlp_decode_exact(ENVELOPE[1:])
        self.assertEqual(len(fields[R]), 31)
        with self.assertRaisesRegex(ValueError, "leading zero"):
            self.verify(edited(R, b"\x00" + fields[R]))

    def test_openssl_error_is_not_counted_as_rejection(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "gave no verdict"):
            self.verify(ENVELOPE, wrong_public=b"\x04" + b"\x07" * 64)

    def test_keccak_at_the_rate_boundary(self) -> None:
        for length, expected in (
            (135, "29e3704feeca7fb9ba229f0fa04d9b36449cf3ad6e1d85d9cfff3a10df9abc3e"),
            (136, "3a5912a7c5faa06ee4fe906253e339467a9ce87d533c65be3c15cb231cdb25f9"),
            (137, "bee7fbb405cb0d91a8775e338c4a5e4b5d6b2d051f687fa942043cffdc73bd28"),
        ):
            self.assertEqual(verifier.keccak256(bytes(length)).hex(), expected)

    def test_threshold_signer_never_names_the_whole_key(self) -> None:
        # The drill sees only signatures, so it cannot tell threshold signing from reconstruction.
        for name in ("examples/exit_threshold_sign.rs", "src/lib.rs"):
            source = (EXPERIMENT / name).read_text()
            for symbol in ("reconstruct_secret_key", "SigningKey"):
                self.assertNotIn(symbol, source, name)


if __name__ == "__main__":
    unittest.main()
