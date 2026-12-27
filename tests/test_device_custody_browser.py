import base64
import copy
import hashlib
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "experiments/device-custody-browser/browser/run.py"
EVIDENCE = ROOT / "experiments/device-custody-browser/evidence/browser-results.json"

SPEC = importlib.util.spec_from_file_location("device_custody_browser_runner", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class DeviceCustodyBrowserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.evidence = json.loads(EVIDENCE.read_text(encoding="utf8"))

    def test_committed_browser_evidence_passes_all_cases_and_trace_validation(self) -> None:
        self.assertTrue(self.evidence["passed"])
        self.assertTrue(self.evidence["report_secret_free"])
        self.assertEqual(self.evidence["unexpected_page_requests"], 0)
        self.assertEqual(self.evidence["page_errors"], 0)
        self.assertIs(self.evidence["console_secret_free"], True)
        self.assertIs(self.evidence["phase1"]["passed"], True)
        self.assertIs(self.evidence["phase1"]["prf_extractable"], False)
        self.assertFalse(self.evidence["phase1"]["webcrypto_extractable"])
        self.assertEqual(self.evidence["phase1"]["webcrypto_export_error"], "InvalidAccessError")
        self.assertEqual(self.evidence["cases"]["secret_leakage_audit"]["leaked_count"], 0)
        self.assertEqual(self.evidence["cases"]["secret_leakage_audit"]["planted_leaks_detected"], 11)
        self.assertEqual(self.evidence["cases"]["secret_leakage_audit"]["secret_needles_checked"], 81)
        self.assertEqual(self.evidence["report_secret_needles_checked"], 81)
        self.assertEqual(
            {name: len(case) for name, case in self.evidence["cases"].items()},
            {  # Number of recorded fields
                "reload_unwrap_and_sign": 7,
                "lock_logout_tamper_and_replacement_passkey": 10,
                "single_device_compromise_and_rotation": 11,
                "revocation_cutoff_race_and_concurrency": 8,
                "recovery_quorum_reenrollment_and_restore": 14,
                "adversarial_malicious_web_and_compromised_service": 11,
                "secret_leakage_audit": 4,
            },
        )
        for name, case in self.evidence["cases"].items():
            for field, value in case.items():
                self.assertIsNot(value, False, f"{name}.{field}")
                self.assertIsNotNone(value, f"{name}.{field}")
            self.assertIs(case["passed"], True, name)
        recovery = self.evidence["cases"]["recovery_quorum_reenrollment_and_restore"]
        self.assertEqual(recovery["dispute_deadline_after_first_objection"], 4)
        self.assertEqual(recovery["dispute_deadline_after_repeat_objection"], 4)
        self.assertEqual(
            self.evidence["harness_sha256"],
            hashlib.sha256(runner.HARNESS.read_bytes()).hexdigest(),
            "Record the evidence again after a harness change",
        )

        validation = runner.validate_trace(self.evidence["trace"])
        self.assertTrue(validation["passed"], validation["errors"])
        self.assertEqual(validation, self.evidence["trace_validation"])
        self.assertEqual(validation["max_generation"], 5)
        self.assertEqual(validation["session_count"], 10)
        self.assertTrue(
            self.evidence["cases"]["recovery_quorum_reenrollment_and_restore"]["storage_persisted_at_gen5"]
        )

    def test_validate_trace_rejects_a_truncated_trace(self) -> None:
        self.assertFalse(runner.validate_trace(self.evidence["trace"][:-1])["passed"])

    def test_validate_trace_rejects_missing_session_id_on_signing_event(self) -> None:
        tampered = copy.deepcopy(self.evidence["trace"])
        tampered[1]["session_id"] = None  # SIGN_RELEASED without session_id
        validation = runner.validate_trace(tampered)
        self.assertFalse(validation["passed"])
        self.assertTrue(any("missing required session_id" in err for err in validation["errors"]))

    def test_validate_trace_rejects_duplicate_session_id(self) -> None:
        tampered = copy.deepcopy(self.evidence["trace"])
        tampered[7]["session_id"] = tampered[1]["session_id"]
        validation = runner.validate_trace(tampered)
        self.assertFalse(validation["passed"])
        self.assertTrue(any("duplicate session_id" in err for err in validation["errors"]))

    def test_validate_trace_rejects_unallowlisted_secret_field(self) -> None:
        tampered = copy.deepcopy(self.evidence["trace"])
        tampered[0]["raw_share"] = "deadbeef" * 4
        validation = runner.validate_trace(tampered)
        self.assertFalse(validation["passed"])
        self.assertTrue(any("schema mismatch" in err for err in validation["errors"]))

    def test_validate_trace_rejects_generation_rollback(self) -> None:
        tampered = copy.deepcopy(self.evidence["trace"])
        tampered[7]["generation"] = 1  # rollback from gen 2 to gen 1
        validation = runner.validate_trace(tampered)
        self.assertFalse(validation["passed"])
        self.assertTrue(any("generation rollback" in err for err in validation["errors"]))

    def test_validate_trace_rejects_non_monotonic_sequence(self) -> None:
        tampered = copy.deepcopy(self.evidence["trace"])
        tampered[2]["seq"] = 99
        validation = runner.validate_trace(tampered)
        self.assertFalse(validation["passed"])
        self.assertTrue(any("non-monotonic seq" in err for err in validation["errors"]))

    def test_validate_trace_rejects_unexpected_verdict(self) -> None:
        tampered = copy.deepcopy(self.evidence["trace"])
        tampered[18]["verdict"] = "passed"  # must be expected_residual for R-22
        validation = runner.validate_trace(tampered)
        self.assertFalse(validation["passed"])
        self.assertTrue(any("mismatch" in err for err in validation["errors"]))

    def test_check_report_secret_free_detects_leaked_needle(self) -> None:
        needle = "0123456789abcdef0123456789abcdef"
        self.assertTrue(runner.check_report_secret_free(self.evidence, [needle]))
        leaked = copy.deepcopy(self.evidence)
        leaked["phase1"]["verifying_key_prefix"] = needle
        self.assertFalse(runner.check_report_secret_free(leaked, [needle]))
        raw = bytes.fromhex(needle)
        for encoded in (
            needle.upper(),
            *(base64.b64encode(b"x" * pad + raw).decode() for pad in range(3)),
            base64.urlsafe_b64encode(raw).decode(),
            list(raw),
        ):
            leaked["phase1"]["verifying_key_prefix"] = encoded
            self.assertFalse(runner.check_report_secret_free(leaked, [needle]), encoded)
