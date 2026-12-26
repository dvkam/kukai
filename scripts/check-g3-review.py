"""Validate the empirical G3 review packet against committed repository artifacts."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKET_DIR = ROOT / 'docs/program/g3-review'

REQUIRED_KEY_TYPES = (
    'ed25519_floor',
    'secp256k1_floor',
    'tezos_tz2',
    'tezos_tz3',
    'tezos_tz4',
    'tezos_tz5',
)
UNAVAILABLE_L2_KEYS = (
    'secp256k1_floor',
    'tezos_tz2',
    'tezos_tz3',
    'tezos_tz4',
    'tezos_tz5',
)
TEZOS_KEY_MAP = {
    'tz1': 'ed25519_floor',
    'tz2': 'tezos_tz2',
    'tz3': 'tezos_tz3',
    'tz4': 'tezos_tz4',
    'tz5': 'tezos_tz5',
}
REQUIRED_DECISIONS = ('Q-06', 'Q-08', 'Q-09', 'Q-27', 'Q-28')
CLOSED_DECISION_STATUSES = frozenset({'decided', 'closed', 'accepted'})
REQUIRED_ARTIFACTS = (
    'docs/program/program-plan-v0.5.1.md',
    'docs/program/poc-scope.md',
    'docs/program/owners.md',
    'docs/program/v1-done.md',
    'docs/program/capabilities/README.md',
    'docs/program/verification/freeze.json',
    'docs/program/verification/initial-obligations-v0.1.json',
    'experiments/minimum-keys-admission/Cargo.lock',
    'experiments/minimum-keys-admission/evidence/native-results.json',
    'experiments/ed25519-signing/Cargo.lock',
    'experiments/ed25519-signing/evidence/native-results.json',
    'experiments/ed25519-signing/browser/evidence/latency-2026-11-25.json',
    'experiments/ed25519-signing/exit/evidence/run.json',
    'experiments/secp256k1-signing/Cargo.lock',
    'experiments/secp256k1-signing/evidence/native-results.json',
    'experiments/secp256k1-signing/browser/evidence/latency-2026-12-24.json',
    'experiments/secp256k1-signing/exit/evidence/run.json',
    'experiments/secp256k1_presignatures/evidence/run.json',
    'experiments/p256-signing/Cargo.lock',
    'experiments/tz4-screen/Cargo.lock',
    'experiments/tz4-screen/evidence/run.json',
    'experiments/device-custody-browser/Cargo.lock',
    'experiments/device-custody-browser/evidence/browser-results.json',
    'experiments/services-comparison/rust/Cargo.lock',
    'experiments/services-comparison/evidence/run.json',
    'experiments/services-comparison/vectors.json',
    'experiments/recovery-model/evidence/run.json',
    'experiments/signing-approval-model/evidence/run.json',
)


def sha256_file(path: Path) -> str:
  return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path) -> dict[str, Any]:
  data = json.loads(path.read_text(encoding='utf-8'))
  if not isinstance(data, dict):
    raise TypeError(f'Expected JSON object in {path}')
  return data


def _assert_close(label: str, actual: float, expected: float, tol: float = 0.05) -> None:
  if abs(actual - expected) > tol:
    raise ValueError(f'{label}: manifest has {expected}, committed artifact has {actual}')


def _assert_equal(label: str, actual: Any, expected: Any) -> None:
  if actual != expected:
    raise ValueError(f'{label}: manifest has {expected!r}, committed artifact has {actual!r}')


def _extract_distinct_states(baseline_path: Path) -> int:
  text = baseline_path.read_text(encoding='utf-8')
  match = re.search(r'(\d+)\s+distinct states found', text)
  if match is None:
    raise ValueError(f'Could not parse distinct state count from {baseline_path}')
  return int(match.group(1))


def check_artifacts(root: Path, manifest: dict[str, Any]) -> None:
  artifacts = manifest.get('artifacts')
  if not isinstance(artifacts, dict) or not artifacts:
    raise ValueError('Manifest must list non-empty artifacts map')
  missing_required = [path for path in REQUIRED_ARTIFACTS if path not in artifacts]
  if missing_required:
    raise ValueError(f'Manifest missing required artifacts: {missing_required}')
  resolved_root = root.resolve()
  for rel_path, expected_sha in artifacts.items():
    if not isinstance(rel_path, str) or not isinstance(expected_sha, str):
      raise TypeError(f'Invalid artifact entry: {rel_path!r}')
    target = (root / rel_path).resolve()
    if not target.is_relative_to(resolved_root):
      raise ValueError(f'Artifact escapes repository root: {rel_path}')
    if not target.is_file():
      raise ValueError(f'Cited artifact missing: {rel_path}')
    actual_sha = sha256_file(target)
    if actual_sha != expected_sha:
      raise ValueError(
          f'Artifact digest mismatch for {rel_path}: expected {expected_sha}, got {actual_sha}'
      )


def check_empirical_counts(root: Path, manifest: dict[str, Any]) -> None:
  counts = manifest.get('empirical_counts')
  if not isinstance(counts, dict):
    raise TypeError('Manifest missing empirical_counts')

  obligations = load_json(root / 'docs/program/verification/initial-obligations-v0.1.json')
  _assert_equal('obligations_frozen', len(obligations['obligations']), counts['obligations_frozen'])

  p3_01 = load_json(root / 'experiments/minimum-keys-admission/evidence/native-results.json')
  _assert_equal('p3_01_tests_total', p3_01['tests']['total'], counts['p3_01_tests_total'])
  _assert_equal('p3_01_tests_passed', p3_01['tests']['passed'], counts['p3_01_tests_passed'])
  _assert_equal('p3_01_tests_failed', p3_01['tests']['failed'], 0)
  ed_dkg = p3_01['measurements']['ed25519_dkg']
  _assert_equal('p3_01_ed25519_dkg_samples', ed_dkg['samples'], counts['p3_01_ed25519_dkg_samples'])
  _assert_equal('p3_01_ed25519_dkg_median_us', ed_dkg['median_us'], counts['p3_01_ed25519_dkg_median_us'])
  secp_deriv = p3_01['measurements']['secp256k1_derivation']
  _assert_equal(
      'p3_01_secp256k1_core_no_hd_bytes',
      secp_deriv['core_no_hd_bytes'],
      counts['p3_01_secp256k1_core_no_hd_bytes'],
  )
  _assert_equal('p3_01_secp256k1_aux_bytes', secp_deriv['aux_bytes'], counts['p3_01_secp256k1_aux_bytes'])

  ed_browser = load_json(root / 'experiments/ed25519-signing/browser/evidence/latency-2026-11-25.json')
  _assert_equal('ed25519_browser_passed', ed_browser['passed'], True)
  _assert_equal('ed25519_browser_samples', len(ed_browser['samples']), counts['ed25519_browser_samples'])
  ed_metrics = ed_browser['warm_summary']['metrics']
  _assert_close(
      'ed25519_browser_solana_dkg_p50_ms',
      round(ed_metrics['solana_dkg_ms']['p50'], 1),
      counts['ed25519_browser_solana_dkg_p50_ms'],
  )
  _assert_close(
      'ed25519_browser_solana_sign_p50_ms',
      round(ed_metrics['solana_sign_ms']['p50'], 1),
      counts['ed25519_browser_solana_sign_p50_ms'],
  )
  _assert_close(
      'ed25519_browser_tezos_dkg_p50_ms',
      round(ed_metrics['tezos_dkg_ms']['p50'], 1),
      counts['ed25519_browser_tezos_dkg_p50_ms'],
  )
  _assert_close(
      'ed25519_browser_tezos_sign_p50_ms',
      round(ed_metrics['tezos_sign_ms']['p50'], 1),
      counts['ed25519_browser_tezos_sign_p50_ms'],
  )

  secp_browser = load_json(root / 'experiments/secp256k1-signing/browser/evidence/latency-2026-12-24.json')
  _assert_equal('secp256k1_browser_passed', secp_browser['passed'], True)
  _assert_equal('secp256k1_browser_samples', len(secp_browser['samples']), counts['secp256k1_browser_samples'])
  setup = secp_browser['setup']['timings_ms']
  setup_total = round(setup['core_dkg_ms'] + setup['safe_primes_ms'] + setup['auxiliary_ms'], 1)
  _assert_close('secp256k1_browser_setup_total_ms', setup_total, counts['secp256k1_browser_setup_total_ms'])
  secp_metrics = secp_browser['warm_summary']['metrics']
  _assert_close(
      'secp256k1_browser_ethereum_sign_p50_ms',
      round(secp_metrics['ethereum_sign_ms']['p50'], 1),
      counts['secp256k1_browser_ethereum_sign_p50_ms'],
  )
  _assert_close(
      'secp256k1_browser_base_sign_p50_ms',
      round(secp_metrics['base_sign_ms']['p50'], 1),
      counts['secp256k1_browser_base_sign_p50_ms'],
  )
  _assert_close(
      'secp256k1_browser_presig_gen_p50_ms',
      round(secp_metrics['presignature_generation_ms']['p50'], 1),
      counts['secp256k1_browser_presig_gen_p50_ms'],
  )
  _assert_close(
      'secp256k1_browser_presig_issue_p50_ms',
      round(secp_metrics['presignature_issue_ms']['p50'], 1),
      counts['secp256k1_browser_presig_issue_p50_ms'],
  )

  presig_tests_src = (root / 'tests/test_secp256k1_presignatures.py').read_text(encoding='utf-8')
  presig_test_count = len(re.findall(r'^\s*def test_', presig_tests_src, re.MULTILINE))
  _assert_equal(
      'secp256k1_presignature_unit_tests',
      presig_test_count,
      counts['secp256k1_presignature_unit_tests'],
  )

  p3_05 = load_json(root / 'experiments/device-custody-browser/evidence/browser-results.json')
  _assert_equal('p3_05_passed', p3_05['passed'], True)
  _assert_equal('p3_05_report_secret_free', p3_05['report_secret_free'], True)
  _assert_equal('p3_05_browser_cases', len(p3_05['cases']), counts['p3_05_browser_cases'])
  _assert_equal('p3_05_trace_events', p3_05['trace_validation']['event_count'], counts['p3_05_trace_events'])
  _assert_equal('p3_05_sessions', p3_05['trace_validation']['session_count'], counts['p3_05_sessions'])
  _assert_equal('p3_05_max_generation', p3_05['trace_validation']['max_generation'], counts['p3_05_max_generation'])
  _assert_equal(
      'p3_05_secret_needles_checked',
      p3_05['report_secret_needles_checked'],
      counts['p3_05_secret_needles_checked'],
  )

  p3_07 = load_json(root / 'experiments/services-comparison/evidence/run.json')
  _assert_equal('p3_07_verus_model_verified', p3_07['baseline']['verified'], counts['p3_07_verus_model_verified'])
  _assert_equal('p3_07_verus_model_errors', p3_07['baseline']['errors'], counts['p3_07_verus_model_errors'])
  _assert_equal(
      'p3_07_verus_executable_verified',
      p3_07['executable_baseline']['verified'],
      counts['p3_07_verus_executable_verified'],
  )
  _assert_equal(
      'p3_07_verus_executable_errors',
      p3_07['executable_baseline']['errors'],
      counts['p3_07_verus_executable_errors'],
  )
  mutations = p3_07['mutations']
  _assert_equal('p3_07_verus_mutations_total', len(mutations), counts['p3_07_verus_mutations_total'])
  _assert_equal(
      'p3_07_verus_mutations_detected',
      sum(1 for item in mutations if item.get('detected') is True),
      counts['p3_07_verus_mutations_detected'],
  )

  p3_07_vectors = load_json(root / 'experiments/services-comparison/vectors.json')
  _assert_equal(
      'p3_07_signing_vectors',
      len(p3_07_vectors['signing_vectors']),
      counts['p3_07_signing_vectors'],
  )
  _assert_equal(
      'p3_07_recovery_vectors',
      len(p3_07_vectors['recovery_vectors']),
      counts['p3_07_recovery_vectors'],
  )
  _assert_equal(
      'p3_07_tezos_encoding_vectors',
      len(p3_07_vectors['tezos_encoding_vectors']),
      counts['p3_07_tezos_encoding_vectors'],
  )

  recovery_run = load_json(root / 'experiments/recovery-model/evidence/run.json')
  _assert_equal('recovery_tlc_exit_code', recovery_run['exit_code'], 0)
  _assert_equal('recovery_tlc_case_files', len(recovery_run['files']), counts['recovery_tlc_case_files'])
  _assert_equal(
      'recovery_tlc_distinct_states',
      _extract_distinct_states(root / 'experiments/recovery-model/evidence/baseline.txt'),
      counts['recovery_tlc_distinct_states'],
  )

  signing_run = load_json(root / 'experiments/signing-approval-model/evidence/run.json')
  _assert_equal('signing_approval_tlc_exit_code', signing_run['exit_code'], 0)
  _assert_equal(
      'signing_approval_tlc_case_files',
      len(signing_run['files']),
      counts['signing_approval_tlc_case_files'],
  )
  _assert_equal(
      'signing_approval_tlc_distinct_states',
      _extract_distinct_states(root / 'experiments/signing-approval-model/evidence/baseline.txt'),
      counts['signing_approval_tlc_distinct_states'],
  )


def _key_admission_unmet(entry: dict[str, Any]) -> bool:
  return bool(
      entry.get('open_blockers')
      or entry.get('critical_advisories')
      or entry.get('independent_review_booked') is not True
      or entry.get('iphone_measured') is not True
      or entry.get('browser_wasm_measured') is not True
      or entry.get('offline_exit_verified') is not True
  )


def check_gate_invariants(root: Path, manifest: dict[str, Any], readme_text: str) -> None:
  if manifest.get('g5_audit_required') is not True:
    raise ValueError('G3 record must explicitly preserve g5_audit_required=true')

  verdict = manifest.get('verdict')
  if verdict not in {'pass', 'blocked', 'fail'}:
    raise ValueError(f'Invalid G3 verdict: {verdict!r}')

  key_types = manifest.get('key_types')
  if not isinstance(key_types, dict):
    raise TypeError('Manifest missing key_types')

  missing_keys = [k for k in REQUIRED_KEY_TYPES if k not in key_types]
  if missing_keys:
    raise ValueError(f'Manifest missing required key types: {missing_keys}')

  artifacts = manifest['artifacts']
  for key_name in REQUIRED_KEY_TYPES:
    entry = key_types[key_name]
    lockfile = entry.get('lockfile')
    if lockfile is not None and lockfile not in artifacts:
      raise ValueError(f'Lockfile {lockfile} for {key_name} must be hashed in artifacts')

  # Unsupported L2 refresh must be explicitly marked unavailable, never passing.
  for key_name in UNAVAILABLE_L2_KEYS:
    if key_types[key_name].get('l2_refresh_status') != 'unavailable':
      raise ValueError(
          f'{key_name} has no production L2 refresh implementation and must mark l2_refresh_status="unavailable"'
      )

  # Default Tezos account recommendation must map to a non-deferred Tezos key type.
  default_tz = manifest.get('default_tezos_account_recommendation')
  if default_tz not in TEZOS_KEY_MAP:
    raise ValueError(f'Unknown default Tezos account type: {default_tz!r}')
  default_key_entry = key_types[TEZOS_KEY_MAP[default_tz]]
  if str(default_key_entry.get('recommendation', '')).startswith('defer'):
    raise ValueError(
        f'Default Tezos account recommendation {default_tz!r} cannot select a deferred key type'
    )

  # Any key marked admitted must satisfy all admission evidence requirements.
  for key_name in REQUIRED_KEY_TYPES:
    entry = key_types[key_name]
    if entry.get('production_gate_status') == 'admitted' and _key_admission_unmet(entry):
      raise ValueError(
          f'{key_name} cannot be marked admitted while blockers, advisories, hardware/browser '
          'measurements, independent review, or offline exit evidence remain unmet'
      )

  # Determine whether G3 is eligible to pass.
  floor_blocked = False
  for floor_key in ('ed25519_floor', 'secp256k1_floor'):
    entry = key_types[floor_key]
    if entry.get('production_gate_status') != 'admitted' or _key_admission_unmet(entry):
      floor_blocked = True

  prereqs = manifest.get('prerequisite_gates', {})
  prereqs_open = any(prereqs.get(gate) != 'passed' for gate in ('G1', 'G2', 'C2', 'C3'))
  signoff_pending = manifest.get('owner_signoff') != 'accepted'

  decisions = manifest.get('architecture_decisions')
  if not isinstance(decisions, dict):
    raise TypeError('Manifest missing architecture_decisions')
  missing_decisions = [d for d in REQUIRED_DECISIONS if d not in decisions]
  if missing_decisions:
    raise ValueError(f'Manifest missing required architecture decisions: {missing_decisions}')
  decisions_open = any(
      not isinstance(decisions[d], dict)
      or decisions[d].get('status') not in CLOSED_DECISION_STATUSES
      for d in REQUIRED_DECISIONS
  )

  if verdict == 'pass' and (floor_blocked or prereqs_open or signoff_pending or decisions_open):
    raise ValueError(
        'G3 verdict cannot be "pass" while floor blockers, open prerequisites, open decisions, '
        'or pending owner sign-off remain'
    )

  if verdict != 'pass' and manifest.get('phase4_custody_tickets_unblocked') is not False:
    raise ValueError('Phase 4 custody-dependent tickets cannot be unblocked before G3 passes')

  # Keep Q-27 ownership row consistent with pending owner sign-off.
  owners_text = (root / 'docs/program/owners.md').read_text(encoding='utf-8')
  q27_rows = [line for line in owners_text.splitlines() if line.startswith('| Q-27 |')]
  if len(q27_rows) != 1:
    raise ValueError('Expected exactly one Q-27 row in docs/program/owners.md')
  if signoff_pending and '| Open |' not in q27_rows[0]:
    raise ValueError('Q-27 must remain Open in docs/program/owners.md while owner_signoff is pending')

  # Verify README reflects the verdict, Q-27, G5 requirement, and has no broken local links.
  if verdict.upper() not in readme_text:
    raise ValueError(f'README must state current verdict {verdict.upper()}')
  for required_token in ('Q-27', 'G5', 'GHSA-8rvc-c42h-gjmq', 'GHSA-4rfx-jcfc-7v4p'):
    if required_token not in readme_text:
      raise ValueError(f'README missing required reference: {required_token}')


def check_readme_counts(manifest: dict[str, Any], readme_text: str) -> None:
  counts = manifest['empirical_counts']
  expected_phrases = (
      f"Frozen {counts['obligations_frozen']} obligations",
      f"{counts['p3_01_ed25519_dkg_median_us'] / 1000:.2f} ms median, {counts['p3_01_ed25519_dkg_samples']} samples",
      f"{counts['p3_01_secp256k1_core_no_hd_bytes']} B `IncompleteKeyShare`",
      f"`AuxInfo` ({counts['p3_01_secp256k1_aux_bytes']:,} B)",
      (
          f"Chromium WASM ({counts['ed25519_browser_samples']} samples: DKG p50 "
          f"{counts['ed25519_browser_solana_dkg_p50_ms']:.1f} ms, sign p50 "
          f"{counts['ed25519_browser_solana_sign_p50_ms']:.1f} ms)"
      ),
      (
          f"Across {counts['ed25519_browser_samples']} measured Chromium WASM samples, Tezos `tz1` "
          f"DKG p50 is **{counts['ed25519_browser_tezos_dkg_p50_ms']:.1f} ms** and signing p50 is "
          f"**{counts['ed25519_browser_tezos_sign_p50_ms']:.1f} ms**"
      ),
      (
          f"Chromium WASM ({counts['secp256k1_browser_samples']} samples: setup "
          f"{counts['secp256k1_browser_setup_total_ms']:,.1f} ms; interactive p50 "
          f"{counts['secp256k1_browser_ethereum_sign_p50_ms']:,.1f} ms ETH / "
          f"{counts['secp256k1_browser_base_sign_p50_ms']:,.1f} ms Base; presig gen p50 "
          f"{counts['secp256k1_browser_presig_gen_p50_ms']:,.1f} ms; presig issue p50 "
          f"{counts['secp256k1_browser_presig_issue_p50_ms']:.1f} ms)"
      ),
      f"{counts['secp256k1_presignature_unit_tests']} presignature metadata tests",
      (
          f"**{counts['p3_05_browser_cases']}** test cases passed, "
          f"**{counts['p3_05_trace_events']}** trace events across "
          f"**{counts['p3_05_sessions']}** sessions and "
          f"**{counts['p3_05_max_generation']}** generations, "
          f"**{counts['p3_05_secret_needles_checked']}** secret needles scanned"
      ),
      (
          f"abstract model (`{counts['p3_07_verus_model_verified']} verified, "
          f"{counts['p3_07_verus_model_errors']} errors`)"
      ),
      (
          f"executable `state_machine.rs` (`{counts['p3_07_verus_executable_verified']} verified, "
          f"{counts['p3_07_verus_executable_errors']} errors`)"
      ),
      (
          f"rejecting **{counts['p3_07_verus_mutations_detected']}/{counts['p3_07_verus_mutations_total']}** "
          'injected safety mutations'
      ),
      (
          f"passing **{counts['p3_07_signing_vectors']}** signing + "
          f"**{counts['p3_07_recovery_vectors']}** recovery frozen vectors"
      ),
      f"across **{counts['p3_07_tezos_encoding_vectors']}** cases",
      (
          f"`Recovery.tla` (**{counts['recovery_tlc_distinct_states']:,}** distinct states, "
          f"**{counts['recovery_tlc_case_files']}** case files)"
      ),
      (
          f"`SigningApproval.tla` (**{counts['signing_approval_tlc_distinct_states']:,}** distinct states, "
          f"**{counts['signing_approval_tlc_case_files']}** case files"
      ),
  )
  for phrase in expected_phrases:
    if phrase not in readme_text:
      raise ValueError(f'README count/metric out of sync with manifest; missing: {phrase!r}')


def verify_g3_packet(root: Path = ROOT, packet_dir: Path | None = None) -> None:
  directory = packet_dir if packet_dir is not None else root / 'docs/program/g3-review'
  manifest = load_json(directory / 'manifest.json')
  readme_text = (directory / 'README.md').read_text(encoding='utf-8')
  check_artifacts(root, manifest)
  check_empirical_counts(root, manifest)
  check_gate_invariants(root, manifest, readme_text)
  check_readme_counts(manifest, readme_text)


def main() -> None:
  verify_g3_packet(ROOT, PACKET_DIR)
  print('G3 review packet artifacts, empirical counts, and gate invariants pass')


if __name__ == '__main__':
  main()
