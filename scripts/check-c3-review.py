#!/usr/bin/env python3
"""Verify the C3 usability and latency evidence ledger against committed JSON artifacts."""

from __future__ import annotations

import hashlib
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
LEDGER_REL = Path("docs/program/c3-review/ledger.json")
README_REL = Path("docs/program/c3-review/README.md")

REQUIRED_UNRUN_TARGETS = {
    "onboarding_complete_journey",
    "returning_auth_reference_devices",
    "primary_interactions_fps",
    "transaction_comprehension",
    "accessibility_v1",
    "recovery_unaided",
    "web_performance_appendix_w",
}

REQUIRED_NO_TARGET_ROWS = {
    "signing_ed25519_wasm_component",
    "signing_secp256k1_wasm_interactive",
    "signing_secp256k1_wasm_presig_issue",
}

REQUIRED_OPEN_GATES = {
    "physical_iphone_measurements",
    "webkit_safari_measurements",
    "g1_measurement_protocol",
    "human_usability_and_c2_recovery",
    "distributed_transport_and_provider_latency",
    "optional_tezos_tz3_production_evidence",
}

ALLOWED_OPEN_GATE_STATUSES = {"UNRUN", "OPEN", "DEFERRED"}
ALLOWED_TARGET_VERDICTS = {"PASS_COMPONENT_ONLY", "FAIL", "UNRUN", "NO_TARGET"}

EXPECTED_OWNER_ACCEPTANCE = "Not claimed"
EXPECTED_OVERALL_VERDICT = "BLOCKED_FAIL_SECP256K1_ONBOARDING"

CANONICAL_ORIGINAL_TARGETS: dict[str, str] = {
    "onboarding_ed25519_wasm_component": "p90 < 60 s, excluding provider delays",
    "onboarding_secp256k1_wasm_component": "p90 < 60 s, excluding provider delays",
    "onboarding_complete_journey": "p90 < 60 s, excluding provider delays",
    "returning_auth_reference_devices": "p90 < 3 s on reference devices",
    "signing_ed25519_wasm_component": "No Section 4 signing target (missing; to be set at G1)",
    "signing_secp256k1_wasm_interactive": "No Section 4 signing target (missing; to be set at G1)",
    "signing_secp256k1_wasm_presig_issue": "No Section 4 signing target (missing; to be set at G1)",
    "primary_interactions_fps": "60 fps web, 120 fps ProMotion iPhone",
    "transaction_comprehension": "Pass rate per task fixed at G1",
    "accessibility_v1": "WCAG 2.2 AA on web, VoiceOver and Dynamic Type on iOS",
    "recovery_unaided": "Unaided participant completion share fixed at G1 (validated at C2)",
    "web_performance_appendix_w": "Chunk/WASM byte gates + Chromium 4x CPU throttle p95 over 10 runs fixed at G1",
}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def nearest_rank(sorted_values: list[float], percentile: float) -> float:
    if not sorted_values:
        raise ValueError("empty sample list")
    rank = max(1, math.ceil((percentile / 100.0) * len(sorted_values)))
    return sorted_values[rank - 1]


def compute_nearest_rank_summary(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    return {
        "min": ordered[0],
        "p50": nearest_rank(ordered, 50),
        "p90": nearest_rank(ordered, 90),
        "p95": nearest_rank(ordered, 95),
        "p99": nearest_rank(ordered, 99),
        "max": ordered[-1],
    }


def resolve_json_path(data: Any, path_parts: list[str | int]) -> Any:
    current = data
    for part in path_parts:
        if isinstance(part, int):
            if not isinstance(current, list) or part < 0 or part >= len(current):
                raise KeyError(f"index {part!r} out of range")
            current = current[part]
        else:
            if not isinstance(current, dict) or part not in current:
                raise KeyError(f"key {part!r} not found")
            current = current[part]
    return current


def values_match(actual: Any, expected: Any) -> bool:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return isinstance(actual, bool) and isinstance(expected, bool) and actual == expected
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return math.isclose(float(actual), float(expected), rel_tol=1e-9, abs_tol=1e-9)
    return bool(actual == expected)


def format_ms_token(value: float) -> str:
    return f"{value:,.1f} ms"


def find_unique_readme_row(readme_lines: list[str], prefix: str) -> str | None:
    matches = [line for line in readme_lines if line.startswith(prefix)]
    if len(matches) != 1:
        return None
    return matches[0]


def parse_markdown_row_cells(row: str) -> list[str]:
    stripped = row.strip().removeprefix("|").removesuffix("|")
    return [cell.strip() for cell in stripped.split("|")]


def discover_evidence_jsons(root: Path) -> set[str]:
    exp_root = root / "experiments"
    if not exp_root.is_dir():
        return set()
    return {
        p.relative_to(root).as_posix()
        for p in exp_root.rglob("*.json")
        if "evidence" in p.parts or "observations" in p.parts
    }


def verify_c3_review(root: Path = REPO_ROOT) -> list[str]:
    errors: list[str] = []
    ledger_path = root / LEDGER_REL
    readme_path = root / README_REL

    if not ledger_path.is_file():
        return [f"Missing ledger file: {LEDGER_REL}"]
    if not readme_path.is_file():
        return [f"Missing ledger README: {README_REL}"]

    try:
        ledger: dict[str, Any] = json.loads(ledger_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"Invalid JSON in {LEDGER_REL}: {exc}"]

    readme_text = readme_path.read_text(encoding="utf-8")
    readme_lines = readme_text.splitlines()

    # 1. Verify baseline hash, owner acceptance, and overall verdict in ledger & README
    baseline_rel = ledger.get("baseline")
    baseline_sha = ledger.get("baseline_sha256")
    if not isinstance(baseline_rel, str) or not isinstance(baseline_sha, str):
        errors.append("Ledger missing baseline or baseline_sha256")
    else:
        baseline_path = root / baseline_rel
        if not baseline_path.is_file():
            errors.append(f"Missing baseline file: {baseline_rel}")
        else:
            actual_sha = sha256_file(baseline_path)
            if actual_sha != baseline_sha:
                errors.append(
                    f"Baseline SHA-256 mismatch: ledger={baseline_sha} actual={actual_sha}"
                )
            if baseline_sha not in readme_text:
                errors.append(f"README missing baseline SHA-256 {baseline_sha}")

    if ledger.get("owner_acceptance") != EXPECTED_OWNER_ACCEPTANCE:
        errors.append(
            f"Ledger owner_acceptance must remain {EXPECTED_OWNER_ACCEPTANCE!r}, "
            f"got {ledger.get('owner_acceptance')!r}"
        )
    owner_line = find_unique_readme_row(readme_lines, "- **Ticket**:")
    if owner_line is None or f"**Owner acceptance**: `{EXPECTED_OWNER_ACCEPTANCE}`" not in owner_line:
        errors.append(
            f"README missing pinned Owner acceptance `{EXPECTED_OWNER_ACCEPTANCE}` on Ticket line"
        )

    if ledger.get("overall_verdict") != EXPECTED_OVERALL_VERDICT:
        errors.append(
            f"Ledger overall_verdict must remain {EXPECTED_OVERALL_VERDICT!r}, "
            f"got {ledger.get('overall_verdict')!r}"
        )
    verdict_line = find_unique_readme_row(readme_lines, "- **Overall C3 verdict**:")
    if verdict_line is None or f"`{EXPECTED_OVERALL_VERDICT}`" not in verdict_line:
        errors.append(
            f"README missing pinned Overall C3 verdict `{EXPECTED_OVERALL_VERDICT}`"
        )

    # 2. Load and hash-check every referenced evidence JSON & check excluded inventory
    loaded_sources: dict[str, Any] = {}
    covered_paths: set[str] = set()
    evidence_sources = ledger.get("evidence_sources")
    if not isinstance(evidence_sources, list) or not evidence_sources:
        errors.append("Ledger evidence_sources must be a non-empty list")
        return errors

    for entry in evidence_sources:
        source_id = entry.get("id")
        rel_path = entry.get("path")
        expected_sha = entry.get("sha256")
        if not isinstance(source_id, str) or not isinstance(rel_path, str):
            errors.append(f"Malformed evidence_sources entry: {entry!r}")
            continue
        if source_id in loaded_sources:
            errors.append(f"Duplicate evidence source id: {source_id}")
            continue
        if not rel_path.startswith("experiments/"):
            errors.append(f"Evidence source {source_id} must live under experiments/: {rel_path}")
            continue
        covered_paths.add(rel_path)
        full_path = root / rel_path
        if not full_path.is_file():
            errors.append(f"Missing evidence source {source_id}: {rel_path}")
            continue
        actual_sha = sha256_file(full_path)
        if actual_sha != expected_sha:
            errors.append(
                f"SHA-256 mismatch for {source_id} ({rel_path}): "
                f"ledger={expected_sha} actual={actual_sha}"
            )
        try:
            loaded_sources[source_id] = json.loads(full_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"Invalid JSON in {rel_path}: {exc}")

    excluded_list = ledger.get("excluded_evidence_files")
    if not isinstance(excluded_list, list):
        errors.append("Ledger excluded_evidence_files must be a list")
        excluded_paths: set[str] = set()
    else:
        excluded_paths = {p for p in excluded_list if isinstance(p, str)}
        overlap = covered_paths & excluded_paths
        if overlap:
            errors.append(f"Files listed in both evidence_sources and excluded_evidence_files: {sorted(overlap)}")
        for ex_path in sorted(excluded_paths):
            if f"`{ex_path}`" not in readme_text:
                errors.append(f"README missing excluded evidence file listing `{ex_path}`")

    discovered = discover_evidence_jsons(root)
    unaccounted = sorted(discovered - covered_paths - excluded_paths)
    if unaccounted:
        errors.append(
            "Unaccounted evidence/observation JSON files under experiments/ "
            f"(update ledger sources/exclusions and tz3/tz4 rows if applicable): {unaccounted}"
        )

    # 3. Recompute nearest-rank percentiles directly from raw samples
    percentile_checks = ledger.get("raw_sample_percentile_checks", [])
    seen_percentile_ids: set[str] = set()
    if not isinstance(percentile_checks, list) or not percentile_checks:
        errors.append("Ledger raw_sample_percentile_checks must be a non-empty list")
    else:
        for check in percentile_checks:
            check_id = check.get("id", "<unknown>")
            if not isinstance(check_id, str) or check_id in seen_percentile_ids:
                errors.append(f"Duplicate or invalid raw_sample_percentile_checks id: {check_id!r}")
                continue
            seen_percentile_ids.add(check_id)
            source_id = check.get("source_id")
            metric = check.get("metric")
            expected_n = check.get("sample_count")
            expected_rounded = check.get("rounded_1dp", {})
            if source_id not in loaded_sources:
                errors.append(f"Percentile check {check_id}: unknown source_id {source_id!r}")
                continue
            src = loaded_sources[source_id]
            raw_samples = src.get("samples")
            if not isinstance(raw_samples, list):
                errors.append(f"Percentile check {check_id}: source {source_id} has no samples list")
                continue
            if len(raw_samples) != expected_n:
                errors.append(
                    f"Percentile check {check_id}: sample count mismatch "
                    f"ledger={expected_n} actual={len(raw_samples)}"
                )
                continue
            values: list[float] = []
            for idx, sample in enumerate(raw_samples):
                timings = sample.get("timings_ms", {}) if isinstance(sample, dict) else {}
                val = timings.get(metric)
                if not isinstance(val, (int, float)) or isinstance(val, bool):
                    errors.append(
                        f"Percentile check {check_id}: sample[{idx}].timings_ms.{metric} not numeric"
                    )
                    break
                values.append(float(val))
            if len(values) != len(raw_samples):
                continue

            computed = compute_nearest_rank_summary(values)
            warm_summary = src.get("warm_summary", {}).get(metric, {})
            row_prefix = check.get("readme_row_prefix")
            readme_cells: list[str] | None = None
            if not isinstance(row_prefix, str) or not row_prefix:
                errors.append(f"Percentile check {check_id}: missing readme_row_prefix")
            else:
                row_line = find_unique_readme_row(readme_lines, row_prefix)
                if row_line is None:
                    errors.append(
                        f"Percentile check {check_id}: README missing unique row {row_prefix!r}"
                    )
                else:
                    readme_cells = parse_markdown_row_cells(row_line)
                    if len(readme_cells) < 10:
                        errors.append(
                            f"Percentile check {check_id}: expected >=10 cells in {row_prefix!r}"
                        )
                        readme_cells = None
                    elif readme_cells[1] != str(expected_n):
                        errors.append(
                            f"Percentile check {check_id}: README sample count cell "
                            f"{readme_cells[1]!r} != {expected_n}"
                        )

            stat_col_index = {"min": 3, "p50": 4, "p90": 5, "p95": 6, "p99": 7, "max": 8}
            for stat_name, computed_val in computed.items():
                if stat_name in warm_summary:
                    reported_val = warm_summary[stat_name]
                    if not values_match(reported_val, computed_val):
                        errors.append(
                            f"Percentile check {check_id}.{stat_name}: source warm_summary "
                            f"{reported_val} != recomputed {computed_val}"
                        )
                expected_1dp = expected_rounded.get(stat_name)
                actual_1dp = round(computed_val, 1)
                if not values_match(actual_1dp, expected_1dp):
                    errors.append(
                        f"Percentile check {check_id}.{stat_name}: "
                        f"ledger={expected_1dp} recomputed_1dp={actual_1dp}"
                    )
                elif readme_cells is not None:
                    expected_cell = f"`{format_ms_token(actual_1dp)}`"
                    actual_cell = readme_cells[stat_col_index[stat_name]]
                    if actual_cell != expected_cell:
                        errors.append(
                            f"README cell mismatch for {check_id}.{stat_name}: "
                            f"expected={expected_cell!r} actual={actual_cell!r}"
                        )

    # 4. Verify every atomic claim against its committed JSON path
    verified_claims = ledger.get("verified_claims", [])
    seen_claim_ids: set[str] = set()
    if not isinstance(verified_claims, list) or not verified_claims:
        errors.append("Ledger verified_claims must be a non-empty list")
    else:
        for claim in verified_claims:
            claim_id = claim.get("id", "<unknown>")
            if claim_id in seen_claim_ids:
                errors.append(f"Duplicate verified_claims id: {claim_id}")
                continue
            seen_claim_ids.add(claim_id)
            source_id = claim.get("source_id")
            json_path = claim.get("json_path")
            expected = claim.get("expected")
            if source_id not in loaded_sources:
                errors.append(f"Claim {claim_id}: unknown source_id {source_id!r}")
                continue
            if not isinstance(json_path, list) or not json_path:
                errors.append(f"Claim {claim_id}: json_path must be a non-empty list")
                continue
            try:
                actual = resolve_json_path(loaded_sources[source_id], json_path)
            except KeyError as exc:
                errors.append(f"Claim {claim_id}: path {json_path!r} failed ({exc})")
                continue
            if not values_match(actual, expected):
                errors.append(
                    f"Claim {claim_id}: value drift in {source_id}{json_path!r}: "
                    f"ledger={expected!r} actual={actual!r}"
                )
            token = claim.get("markdown_token")
            if isinstance(token, str):
                claim_row_prefix = claim.get("readme_row_prefix")
                if not isinstance(claim_row_prefix, str) or not claim_row_prefix:
                    errors.append(f"Claim {claim_id}: markdown_token requires readme_row_prefix")
                else:
                    row_line = find_unique_readme_row(readme_lines, claim_row_prefix)
                    if row_line is None:
                        errors.append(
                            f"Claim {claim_id}: README missing unique row {claim_row_prefix!r}"
                        )
                    elif token not in row_line:
                        errors.append(
                            f"README row {claim_row_prefix!r} missing token {token!r} "
                            f"for claim {claim_id}"
                        )

    # 5. Verify derived onboarding totals and ratios
    derived = ledger.get("derived_checks", {})
    onboarding_target_ms = float(derived.get("onboarding_target_ms", 0.0))
    if not values_match(onboarding_target_ms, 60000.0):
        errors.append(f"onboarding_target_ms must remain 60000.0, got {onboarding_target_ms}")
    returning_auth_target_ms = float(derived.get("returning_auth_target_ms", 0.0))
    if not values_match(returning_auth_target_ms, 3000.0):
        errors.append(
            f"returning_auth_target_ms must remain 3000.0, got {returning_auth_target_ms}"
        )

    secp_wasm_total: float | None = None
    if "secp256k1_browser_wasm" in loaded_sources:
        setup = loaded_sources["secp256k1_browser_wasm"]["setup"]["timings_ms"]
        secp_wasm_total = round(
            float(setup["core_dkg_ms"])
            + float(setup["safe_primes_ms"])
            + float(setup["auxiliary_ms"]),
            1,
        )
        expected_total = derived.get("secp256k1_wasm_setup_total_ms")
        if not values_match(secp_wasm_total, expected_total):
            errors.append(
                f"Derived secp256k1_wasm_setup_total_ms mismatch: "
                f"ledger={expected_total} computed={secp_wasm_total}"
            )
        expected_ratio = derived.get("secp256k1_wasm_setup_ratio_to_target")
        computed_ratio = round(secp_wasm_total / onboarding_target_ms, 1)
        if not values_match(computed_ratio, expected_ratio):
            errors.append(
                f"Derived secp256k1_wasm_setup_ratio_to_target mismatch: "
                f"ledger={expected_ratio} computed={computed_ratio}"
            )
        setup_row_prefix = (
            "| secp256k1 one-time setup (`cggmp24 0.7.0-alpha.3`: "
            "`core_dkg` + `safe_primes` + `auxiliary`) |"
        )
        setup_row = find_unique_readme_row(readme_lines, setup_row_prefix)
        if setup_row is None or format_ms_token(secp_wasm_total) not in setup_row:
            errors.append(
                f"README row {setup_row_prefix!r} missing derived secp256k1 WASM setup total "
                f"{format_ms_token(secp_wasm_total)!r}"
            )

    if "minimum_keys_native" in loaded_sources:
        deriv = loaded_sources["minimum_keys_native"]["measurements"]["secp256k1_derivation"]
        native_core = float(statistics.median(deriv["core_no_hd_ms"]))
        native_total = round(
            native_core + float(deriv["primes_ms"]) + float(deriv["aux_ms"]), 1
        )
        expected_native = derived.get("secp256k1_native_setup_total_ms")
        if not values_match(native_total, expected_native):
            errors.append(
                f"Derived secp256k1_native_setup_total_ms mismatch: "
                f"ledger={expected_native} computed={native_total}"
            )
        expected_native_ratio = derived.get("secp256k1_native_setup_ratio_to_target")
        computed_native_ratio = round(native_total / onboarding_target_ms, 1)
        if not values_match(computed_native_ratio, expected_native_ratio):
            errors.append(
                f"Derived secp256k1_native_setup_ratio_to_target mismatch: "
                f"ledger={expected_native_ratio} computed={computed_native_ratio}"
            )

    # 6. Verify target_verdicts invariants AND row-by-row parity with README Section 4 table
    target_verdicts = ledger.get("target_verdicts", [])
    verdict_by_id: dict[str, dict[str, Any]] = {}
    if not isinstance(target_verdicts, list) or not target_verdicts:
        errors.append("Ledger target_verdicts must be a non-empty list")
    else:
        known_evidence_ids = seen_claim_ids | seen_percentile_ids
        for row in target_verdicts:
            tid = row.get("id")
            if not isinstance(tid, str):
                errors.append(f"Malformed target_verdicts row: {row!r}")
                continue
            if tid in verdict_by_id:
                errors.append(f"Duplicate target_verdicts id: {tid}")
                continue
            verdict_by_id[tid] = row
            if row.get("threshold_revised") is not False:
                errors.append(
                    f"Target {tid}: threshold_revised must be false without owner approval"
                )
            canonical_target = CANONICAL_ORIGINAL_TARGETS.get(tid)
            if canonical_target is None:
                errors.append(f"Target {tid}: not in CANONICAL_ORIGINAL_TARGETS")
            elif row.get("original_target") != canonical_target:
                errors.append(
                    f"Target {tid}: original_target drifted: "
                    f"expected={canonical_target!r} actual={row.get('original_target')!r}"
                )
            verdict = row.get("verdict")
            if verdict not in ALLOWED_TARGET_VERDICTS:
                errors.append(f"Target {tid}: invalid verdict {verdict!r}")
            evidence_ids = row.get("evidence_ids")
            if not isinstance(evidence_ids, list):
                errors.append(f"Target {tid}: evidence_ids must be a list")
            else:
                for eid in evidence_ids:
                    if not isinstance(eid, str) or eid not in known_evidence_ids:
                        errors.append(f"Target {tid}: unknown evidence_id {eid!r}")

            # Verify exact Section 4 README table row (target, verdict, and empirical basis tokens)
            row_prefix = row.get("readme_row_prefix")
            if not isinstance(row_prefix, str) or not row_prefix:
                errors.append(f"Target {tid}: missing readme_row_prefix")
            else:
                readme_row = find_unique_readme_row(readme_lines, row_prefix)
                if readme_row is None:
                    errors.append(f"Target {tid}: README Section 4 missing unique row {row_prefix!r}")
                else:
                    cells = parse_markdown_row_cells(readme_row)
                    if len(cells) != 4:
                        errors.append(
                            f"Target {tid}: expected 4 cells in README Section 4 row, got {len(cells)}"
                        )
                    else:
                        if cells[1] != row.get("original_target"):
                            errors.append(
                                f"Target {tid}: README Section 4 Original target cell drifted: "
                                f"expected={row.get('original_target')!r} actual={cells[1]!r}"
                            )
                        if cells[2] != verdict:
                            errors.append(
                                f"Target {tid}: README Section 4 Verdict cell drifted: "
                                f"expected={verdict!r} actual={cells[2]!r}"
                            )
                        for basis_token in row.get("readme_basis_tokens", []):
                            if basis_token not in cells[3]:
                                errors.append(
                                    f"Target {tid}: README Section 4 Empirical basis missing "
                                    f"{basis_token!r}"
                                )

        if secp_wasm_total is not None and secp_wasm_total > onboarding_target_ms:
            secp_row = verdict_by_id.get("onboarding_secp256k1_wasm_component")
            if not secp_row or secp_row.get("verdict") != "FAIL":
                errors.append(
                    "onboarding_secp256k1_wasm_component must have verdict 'FAIL' "
                    "while secp256k1 WASM setup exceeds 60 s"
                )

        for req_unrun in sorted(REQUIRED_UNRUN_TARGETS):
            row = verdict_by_id.get(req_unrun)
            if not row or row.get("verdict") != "UNRUN":
                errors.append(f"Target {req_unrun} must remain 'UNRUN' until measured")

        for req_no_target in sorted(REQUIRED_NO_TARGET_ROWS):
            row = verdict_by_id.get(req_no_target)
            if not row or row.get("verdict") != "NO_TARGET":
                errors.append(
                    f"Target {req_no_target} must remain 'NO_TARGET' until a signing target is set at G1"
                )

    # 7. Verify open_gates remain explicitly separated and not marked PASS
    open_gates = ledger.get("open_gates", [])
    gate_by_id: dict[str, dict[str, Any]] = {}
    if not isinstance(open_gates, list) or not open_gates:
        errors.append("Ledger open_gates must be a non-empty list")
    else:
        for gate in open_gates:
            gid = gate.get("id")
            status = gate.get("status")
            if not isinstance(gid, str):
                errors.append(f"Malformed open_gates entry: {gate!r}")
                continue
            if gid in gate_by_id:
                errors.append(f"Duplicate open_gates id: {gid}")
                continue
            gate_by_id[gid] = gate
            if status not in ALLOWED_OPEN_GATE_STATUSES:
                errors.append(
                    f"Open gate {gid} has invalid status {status!r}; "
                    f"expected one of {sorted(ALLOWED_OPEN_GATE_STATUSES)}"
                )
        for req_gate in sorted(REQUIRED_OPEN_GATES):
            if req_gate not in gate_by_id:
                errors.append(f"Missing required open gate: {req_gate}")

    return errors


def main() -> int:
    errors = verify_c3_review()
    if errors:
        print("C3 review verification failed:", file=sys.stderr)
        for err in errors:
            print(f"- {err}", file=sys.stderr)
        return 1
    print("C3 usability and latency ledger verification passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
