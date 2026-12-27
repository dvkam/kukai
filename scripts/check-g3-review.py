"""Validate the empirical G3 review packet against committed repository artifacts."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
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
VALID_DECISION_STATUSES = frozenset({'open'}) | CLOSED_DECISION_STATUSES
VALID_PRODUCTION_GATE_STATUSES = frozenset({'admitted', 'blocked', 'deferred'})
VALID_KEY_TIERS = frozenset({'floor', 'optional', 'deferred_post_v1'})
VALID_L2_REFRESH_STATUSES = frozenset({'unavailable', 'verified_poc', 'verified'})
VALID_PREREQ_STATUSES = frozenset({'open', 'passed'})
VALID_OWNER_SIGNOFF_STATUSES = frozenset({'pending', 'accepted'})
VALID_DEFAULT_TEZOS_STATUSES = frozenset({'recommended_pending_owner_decision', 'decided'})
KEY_EVIDENCE_FIELDS = (
    'independent_review_booked',
    'iphone_measured',
    'browser_wasm_measured',
    'offline_exit_verified',
)
EXPECTED_KEY_TIERS: dict[str, str] = {
    'ed25519_floor': 'floor',
    'secp256k1_floor': 'floor',
    'tezos_tz2': 'optional',
    'tezos_tz3': 'optional',
    'tezos_tz4': 'optional',
    'tezos_tz5': 'deferred_post_v1',
}
EXPECTED_KEY_CHAINS: dict[str, list[str]] = {
    'ed25519_floor': ['Solana', 'Tezos tz1'],
    'secp256k1_floor': ['Ethereum', 'Base'],
    'tezos_tz2': ['Tezos tz2'],
    'tezos_tz3': ['Tezos tz3'],
    'tezos_tz4': ['Tezos tz4'],
    'tezos_tz5': ['Tezos tz5'],
}
EXPECTED_KEY_PINS: dict[str, tuple[str, str] | None] = {
    'ed25519_floor': ('frost-ed25519', 'experiments/minimum-keys-admission/Cargo.lock'),
    'secp256k1_floor': ('cggmp24', 'experiments/secp256k1-signing/Cargo.lock'),
    'tezos_tz2': ('cggmp24', 'experiments/secp256k1-signing/Cargo.lock'),
    'tezos_tz3': ('cggmp24', 'experiments/p256-signing/Cargo.lock'),
    'tezos_tz4': None,
    'tezos_tz5': None,
}
LOCKFILE_ADVISORY_CHECKS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ('experiments/minimum-keys-admission/Cargo.lock', 'frost-ed25519', ('ed25519_floor',)),
    ('experiments/minimum-keys-admission/Cargo.lock', 'cggmp24', ('secp256k1_floor',)),
    ('experiments/ed25519-signing/Cargo.lock', 'frost-ed25519', ('ed25519_floor',)),
    ('experiments/device-custody-browser/Cargo.lock', 'frost-ed25519', ('ed25519_floor',)),
    ('experiments/secp256k1-signing/Cargo.lock', 'cggmp24', ('secp256k1_floor', 'tezos_tz2')),
    ('experiments/p256-signing/Cargo.lock', 'cggmp24', ('tezos_tz3',)),
)
REQUIRED_ARTIFACTS = (
    'docs/program/program-plan-v0.5.1.md',
    'docs/program/poc-scope.md',
    'docs/program/decisions.md',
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
    'experiments/secp256k1-signing/browser/evidence/latency-2026-12-25.json',
    'experiments/secp256k1-signing/exit/evidence/namespace-2026-12-25.json',
    'experiments/secp256k1-signing/exit/evidence/threshold-namespace-run.json',
    'experiments/secp256k1-signing/exit/evidence/tz2-local-namespace.json',
    'experiments/secp256k1_presignatures/evidence/run.json',
    'experiments/p256-signing/Cargo.lock',
    'experiments/p256-signing/verify.md',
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
README_KEY_ROW_CELLS = {
    'ed25519_floor': '**Ed25519** (Solana, Tezos `tz1`)',
    'secp256k1_floor': '**secp256k1** (Ethereum, Base)',
    'tezos_tz2': '**Tezos `tz2`** (`secp256k1`)',
    'tezos_tz3': '**Tezos `tz3`** (`P-256` / `Secp256r1`)',
    'tezos_tz4': '**Tezos `tz4`** (`BLS12-381` MinPk)',
    'tezos_tz5': '**Tezos `tz5`** (`ML-DSA-44`)',
}
README_KEY_ROW_PREFIXES = {
    'ed25519_floor': '**Ed25519**',
    'secp256k1_floor': '**secp256k1**',
    'tezos_tz2': '**Tezos `tz2`**',
    'tezos_tz3': '**Tezos `tz3`**',
    'tezos_tz4': '**Tezos `tz4`**',
    'tezos_tz5': '**Tezos `tz5`**',
}
TIER_README_LABELS = {
    'floor': '**Floor**',
    'optional': 'Optional',
    'deferred_post_v1': 'Deferred post-v1',
}
RECOMMENDATION_README_PREFIXES = {
    'candidate_for_admission_after_hardware_and_audit_gates': '**Candidate for admission**',
    'blocked_until_latency_and_audit_gates': '**Blocked**',
    'admit': '**Admit**',
    'defer': '**Defer**',
    'in_scope_not_admitted': '**In scope by owner decision, not admitted**',
    'defer_post_v1': '**Defer post-v1**',
}
L2_README_PREFIXES = {
    'unavailable': '**Unavailable**',
    'verified_poc': '**Verified (PoC)**',
    'verified': '**Verified**',
}
CGGMP24_ADVISORIES_BEFORE_0_7_0 = ('GHSA-8rvc-c42h-gjmq', 'GHSA-4rfx-jcfc-7v4p')
EVM_EXIT_VERIFIED_VALUES = frozenset({
    'Alloy, k256 and OpenSSL verified; changed value, chain ID, encoding and tampered digest/key rejected',
    (
        'Alloy, k256 and OpenSSL verified without key reconstruction; '
        'changed value, chain ID, encoding and tampered digest/key rejected'
    ),
})
UNSELECTED_PIN_README_CELLS = {
    'tezos_tz4': (
        'None selected (`blst 0.3.17` trusted-dealer reference only; '
        '[tz4 lock](../../../experiments/tz4-screen/Cargo.lock))'
    ),
    'tezos_tz5': 'None (address recognition only per `DEC-019`)',
}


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


def _parse_semver(version: str) -> tuple[int, int, int, str]:
  match = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?', version)
  if match is None:
    raise ValueError(f'Unsupported semantic version string: {version!r}')
  return (int(match.group(1)), int(match.group(2)), int(match.group(3)), match.group(4) or '')


def _required_advisories_for_crate(crate: str, version: str) -> tuple[str, ...]:
  if crate == 'cggmp24':
    major, minor, patch, prerelease = _parse_semver(version)
    if (major, minor, patch) < (0, 7, 0) or ((major, minor, patch) == (0, 7, 0) and bool(prerelease)):
      return CGGMP24_ADVISORIES_BEFORE_0_7_0
  return ()


def _read_lockfile_crate_version(lockfile_path: Path, crate_name: str) -> str:
  data = tomllib.loads(lockfile_path.read_text(encoding='utf-8'))
  packages = data.get('package', [])
  versions = sorted({
      pkg['version']
      for pkg in packages
      if isinstance(pkg, dict) and pkg.get('name') == crate_name and isinstance(pkg.get('version'), str)
  })
  if len(versions) != 1:
    raise ValueError(
        f'Expected exactly one version of {crate_name!r} in {lockfile_path}, found {versions!r}'
    )
  return versions[0]


def _load_evidence_json(
    root: Path, label: str, evidence_path: Any, artifacts: dict[str, Any]
) -> dict[str, Any]:
  if not isinstance(evidence_path, str) or not evidence_path:
    raise ValueError(f'{label} requires an evidence file path in manifest artifacts')
  if evidence_path not in artifacts:
    raise ValueError(f'{label} evidence path {evidence_path!r} must be hashed in manifest artifacts')
  target = root / evidence_path
  try:
    data = json.loads(target.read_text(encoding='utf-8'))
  except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
    raise ValueError(
        f'{label} evidence {evidence_path!r} must be a structured JSON evidence record'
    ) from exc
  if not isinstance(data, dict):
    raise TypeError(f'{label} evidence {evidence_path!r} must be a JSON object')
  return data


def _validate_key_evidence_record(
    root: Path,
    key_name: str,
    field: str,
    entry: dict[str, Any],
    evidence_path: Any,
    artifacts: dict[str, Any],
) -> None:
  label = f'{key_name}.{field}'
  record = _load_evidence_json(root, label, evidence_path, artifacts)
  pinned_version = entry.get('pinned_version')

  if field == 'browser_wasm_measured':
    if record.get('passed') is not True:
      raise ValueError(f'{label} evidence {evidence_path!r} must record passed=true')
    if key_name == 'ed25519_floor':
      metrics = record.get('warm_summary', {}).get('metrics', {})
      required = ('solana_dkg_ms', 'solana_sign_ms', 'tezos_dkg_ms', 'tezos_sign_ms')
      if not isinstance(metrics, dict) or any(m not in metrics for m in required):
        raise ValueError(f'{label} evidence {evidence_path!r} missing Ed25519 browser metrics')
      return
    if key_name == 'secp256k1_floor':
      metrics = record.get('warm_summary', {}).get('metrics', {})
      required = ('ethereum_sign_ms', 'base_sign_ms')
      if not isinstance(metrics, dict) or any(m not in metrics for m in required):
        raise ValueError(f'{label} evidence {evidence_path!r} missing secp256k1 browser metrics')
      return
    if record.get('record_type') != 'browser_wasm_measurement' or record.get('subject') != key_name:
      raise ValueError(
          f'{label} evidence {evidence_path!r} must have record_type="browser_wasm_measurement" '
          f'and subject={key_name!r}'
      )
    if pinned_version is not None and record.get('pinned_version') != pinned_version:
      raise ValueError(f'{label} evidence {evidence_path!r} pinned_version does not match {pinned_version!r}')
    return

  if field == 'offline_exit_verified':
    if key_name == 'ed25519_floor':
      expected_lock_sha = artifacts.get('experiments/ed25519-signing/Cargo.lock')
      if (
          record.get('case_id') != 'EXIT'
          or record.get('exit_code') != 0
          or record.get('cargo_lock_sha256') != expected_lock_sha
          or 'experiments/ed25519-signing/exit/check.py' not in str(record.get('command', ''))
      ):
        raise ValueError(f'{label} evidence {evidence_path!r} does not establish Ed25519 offline exit')
      return
    if key_name == 'secp256k1_floor':
      cases = record.get('cases')
      lock_sha = record.get('cargo_lock_sha256')
      expected_lock_sha = artifacts.get('experiments/secp256k1-signing/Cargo.lock')
      if (
          record.get('mode') != 'private_network_namespace'
          or record.get('external_ipv4_route') != 'unreachable'
          or not isinstance(cases, dict)
          or cases.get('chain_1') not in EVM_EXIT_VERIFIED_VALUES
          or cases.get('chain_8453') not in EVM_EXIT_VERIFIED_VALUES
          or cases.get('device_only') != 'refused'
          or cases.get('recovery_only') != 'refused'
          or (lock_sha is not None and lock_sha != expected_lock_sha)
      ):
        raise ValueError(
            f'{label} evidence {evidence_path!r} does not establish current secp256k1 offline exit'
        )
      return
    if key_name == 'tezos_tz2':
      tz2 = record.get('tz2')
      refused = record.get('signer_refused')
      if (
          record.get('mode') != 'private_network_namespace'
          or record.get('external_ipv4_route') != 'unreachable'
          or not isinstance(tz2, dict)
          or tz2.get('taquito_verified') is not True
          or not isinstance(refused, list)
          or not refused
      ):
        raise ValueError(f'{label} evidence {evidence_path!r} does not establish tz2 offline exit')
      return
    if (
        record.get('mode') != 'private_network_namespace'
        or record.get('external_ipv4_route') != 'unreachable'
        or record.get('subject') != key_name
        or record.get('passed') is not True
    ):
      raise ValueError(
          f'{label} evidence {evidence_path!r} does not establish private-namespace offline exit '
          f'for {key_name}'
      )
    return

  if field == 'iphone_measured':
    if (
        record.get('record_type') != 'iphone_measurement'
        or record.get('subject') != key_name
        or record.get('passed') is not True
        or not isinstance(record.get('device_model'), str)
        or not record['device_model'].strip()
        or (pinned_version is not None and record.get('pinned_version') != pinned_version)
    ):
      raise ValueError(
          f'{label} evidence {evidence_path!r} must be a passing iphone_measurement record for '
          f'{key_name} matching pinned_version {pinned_version!r}'
      )
    return

  if field == 'independent_review_booked':
    if (
        record.get('record_type') != 'independent_review_booking'
        or record.get('subject') != key_name
        or record.get('status') != 'booked'
        or not isinstance(record.get('reviewer'), str)
        or not record['reviewer'].strip()
        or (pinned_version is not None and record.get('pinned_version') != pinned_version)
    ):
      raise ValueError(
          f'{label} evidence {evidence_path!r} must be a booked independent_review_booking record '
          f'for {key_name} matching pinned_version {pinned_version!r}'
      )
    return


def _validate_gate_evidence_record(
    root: Path, gate: str, owner: str, evidence_path: Any, artifacts: dict[str, Any]
) -> None:
  label = f'prerequisite_gates.{gate}'
  record = _load_evidence_json(root, label, evidence_path, artifacts)
  if (
      record.get('record_type') != 'gate_decision'
      or record.get('gate') != gate
      or record.get('status') != 'passed'
      or record.get('owner') != owner
  ):
    raise ValueError(
        f'{label} evidence {evidence_path!r} must be a passed gate_decision record for {gate} '
        f'signed by {owner!r}'
    )


def _validate_decision_evidence_record(
    root: Path, qid: str, owner: str, evidence_path: Any, artifacts: dict[str, Any]
) -> dict[str, Any]:
  label = f'architecture_decisions.{qid}'
  record = _load_evidence_json(root, label, evidence_path, artifacts)
  if (
      record.get('record_type') != 'architecture_decision'
      or record.get('question') != qid
      or record.get('status') not in CLOSED_DECISION_STATUSES
      or record.get('owner') != owner
      or not isinstance(record.get('decision'), str)
      or not record['decision'].strip()
  ):
    raise ValueError(
        f'{label} evidence {evidence_path!r} must be a closed architecture_decision record for '
        f'{qid} signed by {owner!r}'
    )
  return record


def _validate_owner_signoff_record(
    root: Path, owner: str, verdict: str, evidence_path: Any, artifacts: dict[str, Any]
) -> None:
  label = 'owner_signoff'
  record = _load_evidence_json(root, label, evidence_path, artifacts)
  if (
      record.get('record_type') != 'gate_signoff'
      or record.get('gate') != 'G3'
      or record.get('owner') != owner
      or record.get('verdict') != verdict
      or record.get('status') != 'accepted'
  ):
    raise ValueError(
        f'{label} evidence {evidence_path!r} must be an accepted G3 gate_signoff record for '
        f'verdict {verdict!r} signed by {owner!r}'
    )


def _parse_owners_question_statuses(owners_path: Path) -> dict[str, str]:
  statuses: dict[str, str] = {}
  for line in owners_path.read_text(encoding='utf-8').splitlines():
    if not line.startswith('| Q-'):
      continue
    cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
    if len(cells) >= 5:
      statuses[cells[0]] = cells[4]
  return statuses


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


def check_lockfile_versions_and_advisories(
    root: Path, manifest: dict[str, Any], readme_text: str
) -> None:
  key_types = manifest.get('key_types')
  if not isinstance(key_types, dict):
    raise TypeError('Manifest missing key_types')
  missing_keys = [k for k in REQUIRED_KEY_TYPES if k not in key_types]
  if missing_keys:
    raise ValueError(f'Manifest missing required key types: {missing_keys}')
  artifacts = manifest['artifacts']
  required_readme_advisories: set[str] = set()

  for key_name in REQUIRED_KEY_TYPES:
    entry = key_types[key_name]
    lockfile = entry.get('lockfile')
    if lockfile is not None and lockfile not in artifacts:
      raise ValueError(f'Lockfile {lockfile} for {key_name} must be hashed in artifacts')

    expected_pin = EXPECTED_KEY_PINS[key_name]
    pinned_crate = entry.get('pinned_crate')
    pinned_version = entry.get('pinned_version')

    if expected_pin is not None:
      expected_crate, expected_lockfile = expected_pin
      if pinned_crate != expected_crate:
        raise ValueError(
            f'{key_name} must pin expected crate {expected_crate!r}, got {pinned_crate!r}'
        )
      if lockfile != expected_lockfile:
        raise ValueError(
            f'{key_name} must use expected lockfile {expected_lockfile!r}, got {lockfile!r}'
        )
      if not isinstance(pinned_version, str) or not pinned_version:
        raise ValueError(f'{key_name} must specify a non-empty pinned_version for {expected_crate!r}')
    elif pinned_crate is None:
      if pinned_version is not None:
        raise ValueError(f'{key_name} has pinned_version without pinned_crate')
      continue

    if not isinstance(lockfile, str):
      raise TypeError(f'{key_name} has pinned_crate {pinned_crate!r} without a lockfile')
    actual_version = _read_lockfile_crate_version(root / lockfile, pinned_crate)
    if pinned_version != actual_version:
      raise ValueError(
          f'{key_name} pinned_version {pinned_version!r} does not match '
          f'{pinned_crate} {actual_version!r} in {lockfile}'
      )
    expected_impl_prefix = f'{pinned_crate} {actual_version}'
    actual_impl = str(entry.get('pinned_implementation', ''))
    if not (actual_impl == expected_impl_prefix or actual_impl.startswith(f'{expected_impl_prefix} ')):
      raise ValueError(
          f'{key_name} pinned_implementation {entry.get("pinned_implementation")!r} '
          f'must match exact version token {expected_impl_prefix!r}'
      )

  # Scan every experiment lockfile independently of manifest key-level pins.
  for lock_rel, crate_name, affected_keys in LOCKFILE_ADVISORY_CHECKS:
    if lock_rel not in artifacts:
      raise ValueError(f'Required lockfile {lock_rel} must be hashed in artifacts')
    actual_version = _read_lockfile_crate_version(root / lock_rel, crate_name)
    required_advisories = _required_advisories_for_crate(crate_name, actual_version)
    if not required_advisories:
      continue
    for key_name in affected_keys:
      listed = set(key_types[key_name].get('critical_advisories') or [])
      missing_advisories = [adv for adv in required_advisories if adv not in listed]
      if missing_advisories:
        raise ValueError(
            f'{key_name} (via {lock_rel}) uses affected {crate_name} {actual_version} and must '
            f'list critical advisories {missing_advisories}'
        )
    required_readme_advisories.update(required_advisories)

  for advisory in sorted(required_readme_advisories):
    if advisory not in readme_text:
      raise ValueError(f'README must list active critical advisory {advisory}')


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

  ed_browser_rel = manifest['key_types']['ed25519_floor']['evidence']['browser_wasm_measured']
  if not isinstance(ed_browser_rel, str) or ed_browser_rel not in manifest['artifacts']:
    raise ValueError('ed25519_floor.browser_wasm_measured must cite a hashed artifact')
  ed_browser = load_json(root / ed_browser_rel)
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

  secp_browser_rel = manifest['key_types']['secp256k1_floor']['evidence']['browser_wasm_measured']
  if not isinstance(secp_browser_rel, str) or secp_browser_rel not in manifest['artifacts']:
    raise ValueError('secp256k1_floor.browser_wasm_measured must cite a hashed artifact')
  secp_browser = load_json(root / secp_browser_rel)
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
  _assert_equal(
      'p3_05_planted_leaks_detected',
      p3_05['cases']['secret_leakage_audit']['planted_leaks_detected'],
      counts['p3_05_planted_leaks_detected'],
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

  owner = manifest.get('accountable_owner')
  if not isinstance(owner, str) or not owner:
    raise ValueError('Manifest missing accountable_owner')

  key_types = manifest.get('key_types')
  if not isinstance(key_types, dict):
    raise TypeError('Manifest missing key_types')

  missing_keys = [k for k in REQUIRED_KEY_TYPES if k not in key_types]
  if missing_keys:
    raise ValueError(f'Manifest missing required key types: {missing_keys}')

  artifacts = manifest['artifacts']

  # Validate canonical enums, tiers, chains, and claim-specific evidence records for every key type.
  for key_name in REQUIRED_KEY_TYPES:
    entry = key_types[key_name]
    gate_status = entry.get('production_gate_status')
    if gate_status not in VALID_PRODUCTION_GATE_STATUSES:
      raise ValueError(
          f'Invalid production_gate_status {gate_status!r} for {key_name}; '
          f'expected one of {sorted(VALID_PRODUCTION_GATE_STATUSES)}'
      )
    tier = entry.get('tier')
    if tier not in VALID_KEY_TIERS or tier != EXPECTED_KEY_TIERS[key_name]:
      raise ValueError(
          f'Invalid tier {tier!r} for {key_name}; expected {EXPECTED_KEY_TIERS[key_name]!r}'
      )
    chains = entry.get('chains')
    if chains != EXPECTED_KEY_CHAINS[key_name]:
      raise ValueError(
          f'Invalid chains {chains!r} for {key_name}; expected {EXPECTED_KEY_CHAINS[key_name]!r}'
      )
    l2_status = entry.get('l2_refresh_status')
    if l2_status not in VALID_L2_REFRESH_STATUSES:
      raise ValueError(
          f'Invalid l2_refresh_status {l2_status!r} for {key_name}; '
          f'expected one of {sorted(VALID_L2_REFRESH_STATUSES)}'
      )
    rec = entry.get('recommendation')
    if rec not in RECOMMENDATION_README_PREFIXES:
      raise ValueError(
          f'Invalid recommendation {rec!r} for {key_name}; '
          f'expected one of {sorted(RECOMMENDATION_README_PREFIXES)}'
      )

    evidence = entry.get('evidence')
    if not isinstance(evidence, dict):
      raise TypeError(f'{key_name} missing evidence map')
    for field in KEY_EVIDENCE_FIELDS:
      if entry.get(field) is True:
        _validate_key_evidence_record(root, key_name, field, entry, evidence.get(field), artifacts)
      elif evidence.get(field) is not None:
        raise ValueError(f'{key_name}.{field} is false but still cites evidence {evidence.get(field)!r}')

  # Unsupported L2 refresh must be explicitly marked unavailable, never passing.
  for key_name in UNAVAILABLE_L2_KEYS:
    if key_types[key_name].get('l2_refresh_status') != 'unavailable':
      raise ValueError(
          f'{key_name} has no production L2 refresh implementation and must mark l2_refresh_status="unavailable"'
      )

  # Owned tz4 accounts are in scope by owner decision (#16, #129), never recommended for deferral.
  if str(key_types['tezos_tz4'].get('recommendation', '')).startswith('defer'):
    raise ValueError('tezos_tz4 is in scope by owner decision (2026-12-26, #16/#129) and cannot recommend deferral')
  q28_rec = str(manifest.get('architecture_decisions', {}).get('Q-28', {}).get('recommendation', '')).lower()
  if 'defer' in q28_rec or 'in scope' not in q28_rec or 'not admitted' not in q28_rec:
    raise ValueError('Q-28 recommendation must reflect tz4 in scope by owner decision, not admitted (no deferral)')
  if 'In scope by owner decision on 26 December 2026, not admitted' not in readme_text:
    raise ValueError('README Q-28 summary must reflect tz4 in scope by owner decision, not admitted')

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

  prereqs = manifest.get('prerequisite_gates')
  if not isinstance(prereqs, dict):
    raise TypeError('Manifest missing prerequisite_gates')
  prereqs_open = False
  for gate in ('G1', 'G2', 'C2', 'C3'):
    gate_entry = prereqs.get(gate)
    if not isinstance(gate_entry, dict):
      raise TypeError(f'Prerequisite gate {gate} must be an object with status and evidence')
    gate_status = gate_entry.get('status')
    if gate_status not in VALID_PREREQ_STATUSES:
      raise ValueError(f'Invalid status {gate_status!r} for prerequisite gate {gate}')
    if gate_status == 'passed':
      _validate_gate_evidence_record(root, gate, owner, gate_entry.get('evidence'), artifacts)
    else:
      if gate_entry.get('evidence') is not None:
        raise ValueError(f'Prerequisite gate {gate} is open but still cites evidence')
      prereqs_open = True

  signoff = manifest.get('owner_signoff')
  if signoff not in VALID_OWNER_SIGNOFF_STATUSES:
    raise ValueError(f'Invalid owner_signoff status: {signoff!r}')
  signoff_pending = signoff != 'accepted'
  if signoff == 'accepted':
    _validate_owner_signoff_record(root, owner, verdict, manifest.get('owner_signoff_evidence'), artifacts)
  elif manifest.get('owner_signoff_evidence') is not None:
    raise ValueError('owner_signoff is pending but still cites owner_signoff_evidence')

  owners_statuses = _parse_owners_question_statuses(root / 'docs/program/owners.md')
  decisions = manifest.get('architecture_decisions')
  if not isinstance(decisions, dict):
    raise TypeError('Manifest missing architecture_decisions')
  missing_decisions = [d for d in REQUIRED_DECISIONS if d not in decisions]
  if missing_decisions:
    raise ValueError(f'Manifest missing required architecture decisions: {missing_decisions}')
  decisions_open = False
  q27_record: dict[str, Any] | None = None
  for d in REQUIRED_DECISIONS:
    if d not in owners_statuses:
      raise ValueError(f'Expected {d} row in docs/program/owners.md')
    dec_entry = decisions[d]
    if not isinstance(dec_entry, dict):
      raise TypeError(f'Architecture decision {d} must be an object')
    dec_status = dec_entry.get('status')
    if dec_status not in VALID_DECISION_STATUSES:
      raise ValueError(f'Invalid status {dec_status!r} for architecture decision {d}')
    owners_status = owners_statuses[d].lower()
    if dec_status in CLOSED_DECISION_STATUSES:
      if owners_status in {'open', 'deferred'}:
        raise ValueError(
            f'Architecture decision {d} is marked {dec_status!r} in manifest but is still '
            f'{owners_statuses[d]!r} in docs/program/owners.md'
        )
      rec_data = _validate_decision_evidence_record(root, d, owner, dec_entry.get('evidence'), artifacts)
      if d == 'Q-27':
        q27_record = rec_data
    else:
      if dec_entry.get('evidence') is not None:
        raise ValueError(f'Architecture decision {d} is open but still cites evidence')
      if owners_status != 'open':
        raise ValueError(
            f'Architecture decision {d} is open in manifest but {owners_statuses[d]!r} '
            'in docs/program/owners.md'
        )
      decisions_open = True

  # Reconcile owner_signoff with Q-27 in docs/program/owners.md.
  q27_owner_status = owners_statuses['Q-27'].lower()
  if signoff_pending and q27_owner_status != 'open':
    raise ValueError('Q-27 must remain Open in docs/program/owners.md while owner_signoff is pending')
  if not signoff_pending and q27_owner_status == 'open':
    raise ValueError('Q-27 cannot remain Open in docs/program/owners.md when owner_signoff is accepted')

  # Validate default Tezos account recommendation and status.
  default_tz = manifest.get('default_tezos_account_recommendation')
  if default_tz not in TEZOS_KEY_MAP:
    raise ValueError(f'Unknown default Tezos account type: {default_tz!r}')
  default_tz_status = manifest.get('default_tezos_account_status')
  if default_tz_status not in VALID_DEFAULT_TEZOS_STATUSES:
    raise ValueError(f'Invalid default_tezos_account_status: {default_tz_status!r}')
  default_key_entry = key_types[TEZOS_KEY_MAP[default_tz]]
  default_key_rec = str(default_key_entry.get('recommendation', ''))
  if default_key_rec.startswith('defer') or default_key_rec == 'in_scope_not_admitted':
    raise ValueError(
        f'Default Tezos account recommendation {default_tz!r} cannot select a deferred or '
        f'unadmitted/unselected key type ({default_key_rec!r})'
    )
  q27_rec = str(decisions['Q-27'].get('recommendation', '')).strip()
  if not (q27_rec == default_tz or q27_rec.startswith(f'{default_tz} ')):
    raise ValueError(
        f'Default Tezos account recommendation {default_tz!r} contradicts Q-27 recommendation {q27_rec!r}'
    )
  if default_tz_status == 'decided' and (
      q27_record is None or q27_record.get('decision') != default_tz
  ):
    raise ValueError(
        f'default_tezos_account_status="decided" requires closed Q-27 evidence matching {default_tz!r}'
    )
  if verdict == 'pass':
    if default_tz_status != 'decided':
      raise ValueError('G3 verdict "pass" requires default_tezos_account_status="decided"')
    if default_key_entry.get('production_gate_status') != 'admitted':
      raise ValueError(
          f'G3 verdict "pass" requires default Tezos account {default_tz!r} to be admitted'
      )

  if verdict == 'pass' and (floor_blocked or prereqs_open or signoff_pending or decisions_open):
    raise ValueError(
        'G3 verdict cannot be "pass" while floor blockers, open prerequisites, open decisions, '
        'or pending owner sign-off remain'
    )

  if verdict != 'pass' and manifest.get('phase4_custody_tickets_unblocked') is not False:
    raise ValueError('Phase 4 custody-dependent tickets cannot be unblocked before G3 passes')

  if verdict.upper() not in readme_text:
    raise ValueError(f'README must state current verdict {verdict.upper()}')
  for required_token in ('Q-27', 'G5'):
    if required_token not in readme_text:
      raise ValueError(f'README missing required reference: {required_token}')


def check_readme_table_and_default(manifest: dict[str, Any], readme_text: str) -> None:
  key_types = manifest['key_types']
  table_rows: dict[str, list[str]] = {}
  for line in readme_text.splitlines():
    if not line.startswith('| '):
      continue
    cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
    if len(cells) != 7:
      continue
    for key_name, prefix in README_KEY_ROW_PREFIXES.items():
      if cells[0].startswith(prefix):
        table_rows[key_name] = cells

  missing_rows = [k for k in REQUIRED_KEY_TYPES if k not in table_rows]
  if missing_rows:
    raise ValueError(f'README key admission table missing rows for: {missing_rows}')

  for key_name in REQUIRED_KEY_TYPES:
    entry = key_types[key_name]
    cells = table_rows[key_name]
    key_cell, tier_cell, pinned_cell, l2_cell, rec_cell, status_cell = (
        cells[0],
        cells[1],
        cells[2],
        cells[4],
        cells[5],
        cells[6],
    )

    expected_key_cell = README_KEY_ROW_CELLS[key_name]
    if key_cell != expected_key_cell:
      raise ValueError(
          f'README table key/chains cell for {key_name} out of sync: '
          f'expected {expected_key_cell!r}, got {key_cell!r}'
      )

    expected_tier_cell = TIER_README_LABELS[entry['tier']]
    if tier_cell != expected_tier_cell:
      raise ValueError(
          f'README table tier cell for {key_name} out of sync with manifest ({entry["tier"]!r}): '
          f'expected {expected_tier_cell!r}, got {tier_cell!r}'
      )

    pinned_crate = entry.get('pinned_crate')
    pinned_version = entry.get('pinned_version')
    if pinned_crate is not None and pinned_version is not None:
      expected_pin = f'`{pinned_crate} {pinned_version}`'
      if expected_pin not in pinned_cell:
        raise ValueError(
            f'README table row for {key_name} must cite {expected_pin}; got {pinned_cell!r}'
        )
    elif key_name in UNSELECTED_PIN_README_CELLS:
      expected_unselected = UNSELECTED_PIN_README_CELLS[key_name]
      if pinned_cell != expected_unselected:
        raise ValueError(
            f'README table unselected implementation cell for {key_name} out of sync: '
            f'expected {expected_unselected!r}, got {pinned_cell!r}'
        )

    l2_status = entry['l2_refresh_status']
    expected_l2 = L2_README_PREFIXES[l2_status]
    if not l2_cell.startswith(expected_l2):
      raise ValueError(
          f'README table L2 refresh for {key_name} out of sync with manifest ({l2_status!r}): '
          f'got {l2_cell!r}'
      )
    if l2_status == 'unavailable' and ('verified' in l2_cell.lower() or 'passed' in l2_cell.lower()):
      raise ValueError(f'README table L2 refresh for {key_name} cannot claim verified/passed')

    rec = entry['recommendation']
    expected_rec = RECOMMENDATION_README_PREFIXES[rec]
    if not rec_cell.startswith(expected_rec):
      raise ValueError(
          f'README table recommendation for {key_name} out of sync with manifest ({rec!r}): '
          f'got {rec_cell!r}'
      )

    gate_status = entry['production_gate_status']
    expected_status_prefix = f'**{gate_status.capitalize()}**'
    if not status_cell.startswith(expected_status_prefix):
      raise ValueError(
          f'README table G3 status for {key_name} out of sync with manifest ({gate_status!r}): '
          f'expected prefix {expected_status_prefix!r}, got {status_cell!r}'
      )

  default_tz = manifest['default_tezos_account_recommendation']
  expected_default_line = f'**Recommendation: `{default_tz}`'
  if expected_default_line not in readme_text:
    raise ValueError(
        f'README default Tezos account recommendation out of sync with manifest: '
        f'expected {expected_default_line!r}'
    )


def check_readme_counts(manifest: dict[str, Any], readme_text: str) -> None:
  counts = manifest['empirical_counts']
  expected_phrases = (
      f"Frozen {counts['obligations_frozen']} obligations",
      f"{counts['p3_01_ed25519_dkg_median_us'] / 1000:.2f} ms median, {counts['p3_01_ed25519_dkg_samples']} samples",
      f"{counts['p3_01_ed25519_dkg_median_us'] / 1000:.2f} ms native median",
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
          f"single-observation all-participants `secp256k1` setup total was "
          f"{counts['secp256k1_browser_setup_total_ms']:,.1f} ms"
      ),
      (
          f"Chromium WASM all-participants run ({counts['secp256k1_browser_samples']} samples: "
          f"single-observation setup {counts['secp256k1_browser_setup_total_ms']:,.1f} ms; "
          f"interactive p50 {counts['secp256k1_browser_ethereum_sign_p50_ms']:,.1f} ms ETH / "
          f"{counts['secp256k1_browser_base_sign_p50_ms']:,.1f} ms Base; presig gen p50 "
          f"{counts['secp256k1_browser_presig_gen_p50_ms']:,.1f} ms; presig issue p50 "
          f"{counts['secp256k1_browser_presig_issue_p50_ms']:.1f} ms)"
      ),
      (
          f"single-observation all-participants browser setup "
          f"(`{counts['secp256k1_browser_setup_total_ms']:,.1f} ms`)"
      ),
      f"{counts['secp256k1_presignature_unit_tests']} presignature metadata tests",
      (
          f"**{counts['p3_05_browser_cases']}** test cases passed, "
          f"**{counts['p3_05_trace_events']}** trace events across "
          f"**{counts['p3_05_sessions']}** sessions and "
          f"**{counts['p3_05_max_generation']}** generations, "
          f"**{counts['p3_05_secret_needles_checked']}** secret needles scanned "
          f"(**0** leaked; **{counts['p3_05_planted_leaks_detected']}/{counts['p3_05_planted_leaks_detected']}** "
          'planted leaks caught)'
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
          f"unbounded Verus proof of pure state machine (**{counts['p3_07_verus_executable_verified']}** "
          f"verified, **{counts['p3_07_verus_mutations_detected']}/{counts['p3_07_verus_mutations_total']}** "
          'mutations caught)'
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
  check_lockfile_versions_and_advisories(root, manifest, readme_text)
  check_empirical_counts(root, manifest)
  check_gate_invariants(root, manifest, readme_text)
  check_readme_table_and_default(manifest, readme_text)
  check_readme_counts(manifest, readme_text)


def main() -> None:
  verify_g3_packet(ROOT, PACKET_DIR)
  print('G3 review packet artifacts, lockfile versions, evidence links, counts, and gate invariants pass')


if __name__ == '__main__':
  main()
