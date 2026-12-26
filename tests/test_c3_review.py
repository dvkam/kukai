from __future__ import annotations

import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "check-c3-review.py"

SPEC = importlib.util.spec_from_file_location("check_c3_review", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
check_c3_review = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_c3_review)


class C3ReviewVerificationTests(unittest.TestCase):
    def _copy_workspace(self, tmp_dir: Path) -> Path:
        root = tmp_dir / "repo"
        shutil.copytree(REPO_ROOT / "docs" / "program", root / "docs" / "program")
        ledger: dict[str, Any] = json.loads(
            (root / "docs" / "program" / "c3-review" / "ledger.json").read_text(encoding="utf-8")
        )
        for src in ledger["evidence_sources"]:
            rel = Path(src["path"])
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / rel, dst)
        for ex in ledger["excluded_evidence_files"]:
            rel = Path(ex)
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / rel, dst)
        return root

    def test_committed_ledger_passes_all_checks(self) -> None:
        errors = check_c3_review.verify_c3_review(REPO_ROOT)
        self.assertEqual(errors, [])

    def test_detects_value_drift_in_ledger_claim(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._copy_workspace(Path(tmp))
            ledger_path = root / "docs" / "program" / "c3-review" / "ledger.json"
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            for claim in ledger["verified_claims"]:
                if claim["id"] == "secp256k1_wasm_safe_primes_ms":
                    claim["expected"] = 12345.0
            ledger_path.write_text(json.dumps(ledger, indent=2), encoding="utf-8")

            errors = check_c3_review.verify_c3_review(root)
            self.assertTrue(
                any("secp256k1_wasm_safe_primes_ms" in err for err in errors),
                f"Expected drift error, got: {errors}",
            )

    def test_detects_raw_sample_tampering_in_evidence_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._copy_workspace(Path(tmp))
            ev_path = (
                root
                / "experiments"
                / "secp256k1-signing"
                / "browser"
                / "evidence"
                / "latency-2026-12-25.json"
            )
            ev = json.loads(ev_path.read_text(encoding="utf-8"))
            ev["samples"][0]["timings_ms"]["ethereum_sign_ms"] = 999999.0
            ev_path.write_text(json.dumps(ev, indent=2), encoding="utf-8")

            errors = check_c3_review.verify_c3_review(root)
            self.assertTrue(any("SHA-256 mismatch" in err for err in errors), errors)
            self.assertTrue(any("secp256k1_ethereum_sign_ms" in err for err in errors), errors)

    def test_detects_markdown_drift_from_verified_numbers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._copy_workspace(Path(tmp))
            readme_path = root / "docs" / "program" / "c3-review" / "README.md"
            text = readme_path.read_text(encoding="utf-8")
            self.assertIn("582,198.0 ms", text)
            readme_path.write_text(text.replace("582,198.0 ms", "582,000.0 ms"), encoding="utf-8")

            errors = check_c3_review.verify_c3_review(root)
            self.assertTrue(
                any("582,198.0 ms" in err for err in errors),
                f"Expected README drift error, got: {errors}",
            )

    def test_rejects_silent_threshold_revision_or_false_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._copy_workspace(Path(tmp))
            ledger_path = root / "docs" / "program" / "c3-review" / "ledger.json"
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            for row in ledger["target_verdicts"]:
                if row["id"] == "onboarding_secp256k1_wasm_component":
                    row["verdict"] = "PASS_COMPONENT_ONLY"
                    row["threshold_revised"] = True
            for gate in ledger["open_gates"]:
                if gate["id"] == "physical_iphone_measurements":
                    gate["status"] = "PASS"
            ledger_path.write_text(json.dumps(ledger, indent=2), encoding="utf-8")

            errors = check_c3_review.verify_c3_review(root)
            self.assertTrue(any("threshold_revised" in err for err in errors), errors)
            self.assertTrue(
                any("onboarding_secp256k1_wasm_component" in err for err in errors), errors
            )
            self.assertTrue(any("physical_iphone_measurements" in err for err in errors), errors)

    def test_rejects_duplicate_target_verdict_hiding_false_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._copy_workspace(Path(tmp))
            ledger_path = root / "docs" / "program" / "c3-review" / "ledger.json"
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            fake_pass = {
                "id": "onboarding_secp256k1_wasm_component",
                "metric": "Duplicate false pass",
                "original_target": "p90 < 60 s, excluding provider delays",
                "threshold_revised": False,
                "verdict": "PASS_COMPONENT_ONLY",
                "evidence_ids": [],
                "readme_row_prefix": "| New wallet onboarding (secp256k1 WASM component) |",
                "readme_basis_tokens": [],
            }
            ledger["target_verdicts"].insert(0, fake_pass)
            ledger_path.write_text(json.dumps(ledger, indent=2), encoding="utf-8")

            errors = check_c3_review.verify_c3_review(root)
            self.assertTrue(
                any("Duplicate target_verdicts id" in err for err in errors),
                f"Expected duplicate verdict error, got: {errors}",
            )

    def test_rejects_broken_evidence_id_in_target_verdict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._copy_workspace(Path(tmp))
            ledger_path = root / "docs" / "program" / "c3-review" / "ledger.json"
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            ledger["target_verdicts"][0]["evidence_ids"].append("renamed_missing_metric")
            ledger_path.write_text(json.dumps(ledger, indent=2), encoding="utf-8")

            errors = check_c3_review.verify_c3_review(root)
            self.assertTrue(
                any("unknown evidence_id 'renamed_missing_metric'" in err for err in errors),
                f"Expected unknown evidence_id error, got: {errors}",
            )

    def test_rejects_silent_edit_to_original_target_or_returning_auth_threshold(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._copy_workspace(Path(tmp))
            ledger_path = root / "docs" / "program" / "c3-review" / "ledger.json"
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            ledger["derived_checks"]["returning_auth_target_ms"] = 10000.0
            for row in ledger["target_verdicts"]:
                if row["id"] == "onboarding_secp256k1_wasm_component":
                    row["original_target"] = "p90 < 1000 s"
            ledger_path.write_text(json.dumps(ledger, indent=2), encoding="utf-8")

            errors = check_c3_review.verify_c3_review(root)
            self.assertTrue(any("returning_auth_target_ms" in err for err in errors), errors)
            self.assertTrue(any("original_target drifted" in err for err in errors), errors)

    def test_detects_single_cell_edit_even_when_value_appears_in_another_row(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._copy_workspace(Path(tmp))
            readme_path = root / "docs" / "program" / "c3-review" / "README.md"
            lines = readme_path.read_text(encoding="utf-8").splitlines()
            replaced = False
            for idx, line in enumerate(lines):
                if line.startswith("| Ed25519 Solana DKG (2-of-3) |"):
                    self.assertIn("`6.8 ms`", line)
                    lines[idx] = line.replace("`6.8 ms`", "`99.9 ms`", 1)
                    replaced = True
                    break
            self.assertTrue(replaced)
            readme_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

            errors = check_c3_review.verify_c3_review(root)
            self.assertTrue(
                any("ed25519_solana_dkg_ms.p50" in err for err in errors),
                f"Expected row-anchored cell mismatch for Solana DKG p50, got: {errors}",
            )

    def test_catches_all_review_mutations_in_readme_and_ledger(self) -> None:
        readme_mutations = [
            (
                "secp onboarding verdict PASS",
                "| New wallet onboarding (secp256k1 WASM component) | p90 < 60 s, excluding provider delays | FAIL |",
                "| New wallet onboarding (secp256k1 WASM component) | p90 < 60 s, excluding provider delays | PASS |",
            ),
            (
                "overall verdict PASS",
                "`BLOCKED_FAIL_SECP256K1_ONBOARDING`",
                "`PASS`",
            ),
            (
                "target 60 s -> 1000 s",
                "| New wallet onboarding (secp256k1 WASM component) | p90 < 60 s, excluding provider delays |",
                "| New wallet onboarding (secp256k1 WASM component) | p90 < 1000 s, excluding provider delays |",
            ),
            (
                "returning login UNRUN -> PASS",
                "| Returning authentication | p90 < 3 s on reference devices | UNRUN |",
                "| Returning authentication | p90 < 3 s on reference devices | PASS |",
            ),
            (
                "section 4 eth p90 edit",
                "Ethereum p90 `19,193.6 ms`",
                "Ethereum p90 `1,193.6 ms`",
            ),
            (
                "cold base sign edit",
                "`17,388.5 ms` cold",
                "`173.5 ms` cold",
            ),
        ]
        for label, old, new in readme_mutations:
            with self.subTest(mutation=label), tempfile.TemporaryDirectory() as tmp:
                root = self._copy_workspace(Path(tmp))
                readme_path = root / "docs" / "program" / "c3-review" / "README.md"
                text = readme_path.read_text(encoding="utf-8")
                self.assertIn(old, text, f"Setup failed for {label}")
                readme_path.write_text(text.replace(old, new, 1), encoding="utf-8")
                errors = check_c3_review.verify_c3_review(root)
                self.assertTrue(errors, f"Mutation {label!r} unexpectedly passed")

        # Ledger-level mutations: slow signing verdict, overall_verdict, owner_acceptance
        ledger_cases = [
            ("signing verdict PASS_COMPONENT_ONLY", lambda d: d["target_verdicts"][5].update({"verdict": "PASS_COMPONENT_ONLY"})),
            ("ledger overall_verdict PASS", lambda d: d.update({"overall_verdict": "PASS"})),
            ("ledger owner_acceptance Accepted", lambda d: d.update({"owner_acceptance": "Accepted"})),
        ]
        for label, mutator in ledger_cases:
            with self.subTest(mutation=label), tempfile.TemporaryDirectory() as tmp:
                root = self._copy_workspace(Path(tmp))
                ledger_path = root / "docs" / "program" / "c3-review" / "ledger.json"
                ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
                mutator(ledger)
                ledger_path.write_text(json.dumps(ledger, indent=2), encoding="utf-8")
                errors = check_c3_review.verify_c3_review(root)
                self.assertTrue(errors, f"Ledger mutation {label!r} unexpectedly passed")

    def test_detects_new_unaccounted_evidence_json_such_as_tz3(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._copy_workspace(Path(tmp))
            new_ev = root / "experiments" / "tz3-signing" / "evidence" / "run.json"
            new_ev.parent.mkdir(parents=True, exist_ok=True)
            new_ev.write_text('{"exit_code": 0}\n', encoding="utf-8")

            errors = check_c3_review.verify_c3_review(root)
            self.assertTrue(
                any("Unaccounted evidence/observation JSON files" in err for err in errors),
                f"Expected unaccounted evidence error, got: {errors}",
            )


if __name__ == "__main__":
    unittest.main()
