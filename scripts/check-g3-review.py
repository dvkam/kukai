#!/usr/bin/env python3
"""Verify consistency between the G3 review packet, manifest, and committed artifacts.

Checks:
- SHA-256 digests of frozen baseline, lockfiles, and evidence files in manifest.json.
- Expected crate/lockfile pins (exact version tokens) and advisory requirements across all locks.
- Empirical counts and measurements directly against committed JSON and log artifacts.
- Committed offline exit evidence (including separate reconstruction and threshold EVM runs).
- Gate invariants while G3 is blocked (canonical enums, no premature admission/pass/unblock,
  non-empty open_blockers on blocked keys, no recommendation='admit' on non-admitted keys,
  bidirectional owners.md reconciliation, Q-27/Q-28 owner-decision checks).
- Full README-to-manifest consistency: verdict line, owner sign-off, Section 1 key table
  (chains, tier, selected/unselected pins, L2, recommendation, status), Section 2 Q-27 default,
  Section 3 decision statuses, Section 4 prerequisite gate statuses, and published metric values.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PACKET_DIR = ROOT / 'docs/program/g3-review'
MANIFEST_PATH = PACKET_DIR / 'manifest.json'
README_PATH = PACKET_DIR / 'README.md'

REQUIRED_KEY_TYPES = (
    'ed25519_floor',
    'secp256k1_floor',
    'tezos_tz2',
    'tezos_tz3',
    'tezos_tz4',
    'tezos_tz5',
)
FLOOR_KEY_TYPES = ('ed25519_floor', 'secp256k1_floor')
REQUIRED_PREREQUISITES = ('G1', 'G2', 'C2', 'C3')
REQUIRED_DECISIONS = ('Q-06', 'Q-08', 'Q-09', 'Q-27', 'Q-28')

VALID_PRODUCTION_GATE_STATUSES = frozenset({'admitted', 'blocked', 'deferred'})
VALID_KEY_TIERS = frozenset({'floor', 'optional', 'deferred_post_v1'})
VALID_L2_REFRESH_STATUSES = frozenset({'unavailable', 'verified_poc', 'verified'})

EXPECTED_KEY_TIERS = {
    'ed25519_floor': 'floor',
    'secp256k1_floor': 'floor',
    'tezos_tz2': 'optional',
    'tezos_tz3': 'optional',
    'tezos_tz4': 'optional',
    'tezos_tz5': 'deferred_post_v1',
}
EXPECTED_KEY_CHAINS = {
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
REQUIRED_ARTIFACT_PATHS = (
    'docs/program/program-plan-v0.5.1.md',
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

CGGMP24_ADVISORIES_BEFORE_0_7_0 = ('GHSA-8rvc-c42h-gjmq', 'GHSA-4rfx-jcfc-7v4p')
EVM_RECONSTRUCTION_VERIFIED = (
    'Alloy, k256 and OpenSSL verified; changed value, chain ID, encoding and tampered digest/key rejected'
)
EVM_THRESHOLD_VERIFIED = (
    'Alloy, k256 and OpenSSL verified without key reconstruction; '
    'changed value, chain ID, encoding and tampered digest/key rejected'
)

README_KEY_PREFIXES = {
    'ed25519_floor': '**Ed25519**',
    'secp256k1_floor': '**secp256k1**',
    'tezos_tz2': '**Tezos `tz2`**',
    'tezos_tz3': '**Tezos `tz3`**',
    'tezos_tz4': '**Tezos `tz4`**',
    'tezos_tz5': '**Tezos `tz5`**',
}
README_KEY_CELLS = {
    'ed25519_floor': '**Ed25519** (Solana, Tezos `tz1`)',
    'secp256k1_floor': '**secp256k1** (Ethereum, Base)',
    'tezos_tz2': '**Tezos `tz2`** (`secp256k1`)',
    'tezos_tz3': '**Tezos `tz3`** (`P-256` / `Secp256r1`)',
    'tezos_tz4': '**Tezos `tz4`** (`BLS12-381` MinPk)',
    'tezos_tz5': '**Tezos `tz5`** (`ML-DSA-44`)',
}
README_TIER_CELLS = {
    'floor': '**Floor**',
    'optional': 'Optional',
    'deferred_post_v1': 'Deferred post-v1',
}
UNSELECTED_PIN_README_CELLS = {
    'tezos_tz4': (
        'None selected (`blst 0.3.17` trusted-dealer reference only; '
        '[tz4 lock](../../../experiments/tz4-screen/Cargo.lock))'
    ),
    'tezos_tz5': 'None (address recognition only per `DEC-019`)',
}
RECOMMENDATION_README_PHRASES = {
    'candidate_for_admission_after_hardware_and_audit_gates': '**Candidate for admission**',
    'blocked_until_latency_and_audit_gates': '**Blocked**',
    'defer': '**Defer**',
    'in_scope_not_admitted': (
        '**In scope by owner decision, not admitted**; no library without a dealer selected yet'
    ),
    'defer_post_v1': '**Defer post-v1**',
}
VALID_RECOMMENDATIONS = frozenset(RECOMMENDATION_README_PHRASES.keys())
STATUS_README_PREFIXES = {
    'admitted': '**Admitted**',
    'blocked': '**Blocked**',
    'deferred': '**Deferred**',
}
L2_README_PREFIXES = {
    'unavailable': '**Unavailable**',
    'verified_poc': '**Verified (PoC)**',
    'verified': '**Verified**',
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
  match = re.search(r'(\d+)\s+distinct states found', baseline_path.read_text(encoding='utf-8'))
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
  versions = sorted({
      pkg['version']
      for pkg in data.get('package', [])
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
  try:
    data = json.loads((root / evidence_path).read_text(encoding='utf-8'))
  except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
    raise ValueError(
        f'{label} evidence {evidence_path!r} must be a structured JSON evidence record'
    ) from exc
  if not isinstance(data, dict):
    raise TypeError(f'{label} evidence {evidence_path!r} must be a JSON object')
  return data


def _parse_owners_question_statuses(owners_path: Path) -> dict[str, str]:
  statuses: dict[str, str] = {}
  for line in owners_path.read_text(encoding='utf-8').splitlines():
    stripped = line.strip()
    if not stripped.startswith('|'):
      continue
    cells = [cell.strip() for cell in stripped.strip('|').split('|')]
    if len(cells) >= 5 and re.fullmatch(r'Q-\d+', cells[0]):
      statuses[cells[0]] = cells[4].lower()
  return statuses


def _validate_committed_key_evidence(
    root: Path, key_name: str, entry: dict[str, Any], artifacts: dict[str, Any]
) -> None:
  evidence = entry.get('evidence')
  if not isinstance(evidence, dict):
    raise TypeError(f'key_types.{key_name}.evidence must be a mapping')

  # Validate browser WASM evidence if claimed.
  if entry.get('browser_wasm_measured') is True:
    path = evidence.get('browser_wasm_measured')
    rec = _load_evidence_json(root, f'{key_name}.browser_wasm_measured', path, artifacts)
    if rec.get('passed') is not True:
      raise ValueError(f'{key_name}.browser_wasm_measured evidence {path!r} must record passed=true')
    metrics = rec.get('warm_summary', {}).get('metrics', {})
    if key_name == 'ed25519_floor':
      req = ('solana_dkg_ms', 'solana_sign_ms', 'tezos_dkg_ms', 'tezos_sign_ms')
      if not isinstance(metrics, dict) or any(m not in metrics for m in req):
        raise ValueError(f'{key_name}.browser_wasm_measured evidence {path!r} missing Ed25519 metrics')
    elif key_name == 'secp256k1_floor':
      req = ('ethereum_sign_ms', 'base_sign_ms')
      if not isinstance(metrics, dict) or any(m not in metrics for m in req):
        raise ValueError(f'{key_name}.browser_wasm_measured evidence {path!r} missing secp256k1 metrics')
    else:
      raise ValueError(f'{key_name}.browser_wasm_measured has no committed browser artifact yet')
  elif evidence.get('browser_wasm_measured') is not None:
    raise ValueError(f'{key_name}.browser_wasm_measured is false but cites an evidence path')

  # Validate offline exit evidence if claimed.
  if entry.get('offline_exit_verified') is True:
    path = evidence.get('offline_exit_verified')
    rec = _load_evidence_json(root, f'{key_name}.offline_exit_verified', path, artifacts)
    if key_name == 'ed25519_floor':
      if (
          rec.get('case_id') != 'EXIT'
          or rec.get('exit_code') != 0
          or rec.get('cargo_lock_sha256') != artifacts.get('experiments/ed25519-signing/Cargo.lock')
          or 'experiments/ed25519-signing/exit/check.py' not in str(rec.get('command', ''))
      ):
        raise ValueError(f'{key_name}.offline_exit_verified evidence {path!r} does not establish Ed25519 exit')
    elif key_name == 'secp256k1_floor':
      cases = rec.get('cases')
      lock_sha = rec.get('cargo_lock_sha256')
      expected_lock_sha = artifacts.get('experiments/secp256k1-signing/Cargo.lock')
      if (
          rec.get('mode') != 'private_network_namespace'
          or rec.get('external_ipv4_route') != 'unreachable'
          or not isinstance(cases, dict)
          or cases.get('chain_1') != EVM_RECONSTRUCTION_VERIFIED
          or cases.get('chain_8453') != EVM_RECONSTRUCTION_VERIFIED
          or cases.get('device_only') != 'refused'
          or cases.get('recovery_only') != 'refused'
          or (lock_sha is not None and lock_sha != expected_lock_sha)
      ):
        raise ValueError(
            f'{key_name}.offline_exit_verified evidence {path!r} does not establish secp256k1 reconstruction exit'
        )
      # Validate threshold exit run separately and require 'without key reconstruction'.
      tpath = evidence.get('offline_threshold_exit_verified')
      trec = _load_evidence_json(root, f'{key_name}.offline_threshold_exit_verified', tpath, artifacts)
      tcases = trec.get('cases')
      tlock_sha = trec.get('cargo_lock_sha256')
      if (
          trec.get('mode') != 'private_network_namespace'
          or trec.get('external_ipv4_route') != 'unreachable'
          or not isinstance(tcases, dict)
          or tcases.get('chain_1') != EVM_THRESHOLD_VERIFIED
          or tcases.get('chain_8453') != EVM_THRESHOLD_VERIFIED
          or tcases.get('device_only') != 'refused'
          or tcases.get('recovery_only') != 'refused'
          or (tlock_sha is not None and tlock_sha != expected_lock_sha)
      ):
        raise ValueError(
            f'{key_name}.offline_threshold_exit_verified evidence {tpath!r} does not establish '
            'secp256k1 threshold exit without key reconstruction'
        )
    elif key_name == 'tezos_tz2':
      tz2 = rec.get('tz2')
      refused = rec.get('signer_refused')
      if (
          rec.get('mode') != 'private_network_namespace'
          or rec.get('external_ipv4_route') != 'unreachable'
          or not isinstance(tz2, dict)
          or tz2.get('taquito_verified') is not True
          or not isinstance(refused, list)
          or not refused
      ):
        raise ValueError(f'{key_name}.offline_exit_verified evidence {path!r} does not establish tz2 exit')
    else:
      raise ValueError(f'{key_name}.offline_exit_verified has no committed offline exit JSON yet')
  elif evidence.get('offline_exit_verified') is not None:
    raise ValueError(f'{key_name}.offline_exit_verified is false but cites an evidence path')

  # While G3 is blocked, iPhone measurements and booked independent reviews do not exist yet.
  for unrun_field in ('iphone_measured', 'independent_review_booked'):
    if entry.get(unrun_field) is not False or evidence.get(unrun_field) is not None:
      raise ValueError(
          f'{key_name}.{unrun_field} must remain false with null evidence while G3 is blocked'
      )


def check_artifacts(root: Path, manifest: dict[str, Any]) -> None:
  artifacts = manifest.get('artifacts')
  if not isinstance(artifacts, dict) or not artifacts:
    raise ValueError('manifest.artifacts must be a non-empty mapping of relative paths to SHA-256 digests')
  missing_required = [path for path in REQUIRED_ARTIFACT_PATHS if path not in artifacts]
  if missing_required:
    raise ValueError(f'manifest.artifacts missing required evidence/baseline paths: {missing_required}')
  for rel_path, expected_sha in artifacts.items():
    target = root / rel_path
    if not target.is_file():
      raise ValueError(f'Missing cited artifact: {rel_path}')
    actual_sha = sha256_file(target)
    if actual_sha != expected_sha:
      raise ValueError(f'SHA-256 mismatch for {rel_path}: manifest={expected_sha}, actual={actual_sha}')


def check_lockfile_versions_and_advisories(
    root: Path, manifest: dict[str, Any], readme_text: str
) -> None:
  key_types = manifest.get('key_types')
  if not isinstance(key_types, dict):
    raise TypeError('manifest.key_types must be a mapping')
  missing = [name for name in REQUIRED_KEY_TYPES if name not in key_types]
  if missing:
    raise ValueError(f'manifest.key_types missing required key types: {missing}')

  artifacts = manifest.get('artifacts', {})
  for key_name in REQUIRED_KEY_TYPES:
    entry = key_types[key_name]
    expected_pin = EXPECTED_KEY_PINS[key_name]
    pinned_crate = entry.get('pinned_crate')
    pinned_version = entry.get('pinned_version')
    lockfile_rel = entry.get('lockfile')

    if expected_pin is None:
      if pinned_crate is not None or pinned_version is not None:
        raise ValueError(f'{key_name} must not declare a selected pinned_crate/pinned_version yet')
      continue

    expected_crate, expected_lock = expected_pin
    if pinned_crate != expected_crate or lockfile_rel != expected_lock or not isinstance(pinned_version, str):
      raise ValueError(
          f'{key_name} must pin {expected_crate!r} in {expected_lock!r} with a string pinned_version'
      )
    if lockfile_rel not in artifacts:
      raise ValueError(f'{key_name} lockfile {lockfile_rel!r} must be hashed in manifest.artifacts')
    actual_version = _read_lockfile_crate_version(root / lockfile_rel, expected_crate)
    if pinned_version != actual_version:
      raise ValueError(
          f'{key_name} pinned_version={pinned_version!r} does not match {lockfile_rel} '
          f'({expected_crate}=={actual_version!r})'
      )
    expected_impl = f'{expected_crate} {actual_version}'
    actual_impl = str(entry.get('pinned_implementation', ''))
    if not (actual_impl == expected_impl or actual_impl.startswith(f'{expected_impl} ')):
      raise ValueError(
          f'{key_name} pinned_implementation {actual_impl!r} must match exact version token {expected_impl!r}'
      )

  for lock_rel, crate_name, affected_keys in LOCKFILE_ADVISORY_CHECKS:
    if lock_rel not in artifacts:
      raise ValueError(f'Lockfile {lock_rel!r} must be hashed in manifest.artifacts')
    actual_version = _read_lockfile_crate_version(root / lock_rel, crate_name)
    required_advisories = _required_advisories_for_crate(crate_name, actual_version)
    if not required_advisories:
      continue
    for key_name in affected_keys:
      recorded = key_types[key_name].get('critical_advisories', [])
      if not isinstance(recorded, list):
        raise TypeError(f'{key_name}.critical_advisories must be a list')
      for advisory in required_advisories:
        if advisory not in recorded:
          raise ValueError(
              f'{lock_rel} pins {crate_name} {actual_version}, requiring {advisory} in '
              f'{key_name}.critical_advisories'
          )
        if advisory not in readme_text:
          raise ValueError(
              f'{lock_rel} pins {crate_name} {actual_version}, requiring {advisory} in README.md'
          )


def check_empirical_counts(root: Path, manifest: dict[str, Any]) -> None:
  counts = manifest.get('empirical_counts')
  if not isinstance(counts, dict):
    raise TypeError('manifest.empirical_counts must be a mapping')
  artifacts = manifest.get('artifacts', {})

  obligations = load_json(root / 'docs/program/verification/initial-obligations-v0.1.json')
  _assert_equal('obligations_frozen', len(obligations['obligations']), counts['obligations_frozen'])

  native = load_json(root / 'experiments/minimum-keys-admission/evidence/native-results.json')
  _assert_equal('p3_01_tests_total', native['tests']['total'], counts['p3_01_tests_total'])
  _assert_equal('p3_01_tests_passed', native['tests']['passed'], counts['p3_01_tests_passed'])
  ed_dkg = native['measurements']['ed25519_dkg']
  _assert_equal('p3_01_ed25519_dkg_samples', ed_dkg['samples'], counts['p3_01_ed25519_dkg_samples'])
  _assert_equal('p3_01_ed25519_dkg_median_us', ed_dkg['median_us'], counts['p3_01_ed25519_dkg_median_us'])
  secp_deriv = native['measurements']['secp256k1_derivation']
  _assert_equal('p3_01_secp256k1_core_no_hd_bytes', secp_deriv['core_no_hd_bytes'], counts['p3_01_secp256k1_core_no_hd_bytes'])
  _assert_equal('p3_01_secp256k1_aux_bytes', secp_deriv['aux_bytes'], counts['p3_01_secp256k1_aux_bytes'])

  ed_browser_rel = manifest['key_types']['ed25519_floor']['evidence']['browser_wasm_measured']
  if not isinstance(ed_browser_rel, str) or ed_browser_rel not in artifacts:
    raise ValueError('ed25519_floor.browser_wasm_measured must cite a hashed artifact')
  ed_browser = load_json(root / ed_browser_rel)
  ed_metrics = ed_browser['warm_summary']['metrics']
  _assert_equal('ed25519_browser_samples', ed_browser['warm_summary']['passed'], counts['ed25519_browser_samples'])
  _assert_close('ed25519_browser_solana_dkg_p50_ms', ed_metrics['solana_dkg_ms']['p50'], counts['ed25519_browser_solana_dkg_p50_ms'])
  _assert_close('ed25519_browser_solana_sign_p50_ms', ed_metrics['solana_sign_ms']['p50'], counts['ed25519_browser_solana_sign_p50_ms'])
  _assert_close('ed25519_browser_tezos_dkg_p50_ms', ed_metrics['tezos_dkg_ms']['p50'], counts['ed25519_browser_tezos_dkg_p50_ms'])
  _assert_close('ed25519_browser_tezos_sign_p50_ms', ed_metrics['tezos_sign_ms']['p50'], counts['ed25519_browser_tezos_sign_p50_ms'])

  secp_browser_rel = manifest['key_types']['secp256k1_floor']['evidence']['browser_wasm_measured']
  if not isinstance(secp_browser_rel, str) or secp_browser_rel not in artifacts:
    raise ValueError('secp256k1_floor.browser_wasm_measured must cite a hashed artifact')
  secp_browser = load_json(root / secp_browser_rel)
  secp_setup = secp_browser['setup']['timings_ms']
  secp_setup_total = float(secp_setup['core_dkg_ms']) + float(secp_setup['safe_primes_ms']) + float(secp_setup['auxiliary_ms'])
  secp_metrics = secp_browser['warm_summary']['metrics']
  _assert_equal('secp256k1_browser_samples', secp_browser['warm_summary']['passed'], counts['secp256k1_browser_samples'])
  _assert_close('secp256k1_browser_setup_total_ms', secp_setup_total, counts['secp256k1_browser_setup_total_ms'])
  _assert_close('secp256k1_browser_ethereum_sign_p50_ms', secp_metrics['ethereum_sign_ms']['p50'], counts['secp256k1_browser_ethereum_sign_p50_ms'])
  _assert_close('secp256k1_browser_base_sign_p50_ms', secp_metrics['base_sign_ms']['p50'], counts['secp256k1_browser_base_sign_p50_ms'])
  _assert_close('secp256k1_browser_presig_gen_p50_ms', secp_metrics['presignature_generation_ms']['p50'], counts['secp256k1_browser_presig_gen_p50_ms'])
  _assert_close('secp256k1_browser_presig_issue_p50_ms', secp_metrics['presignature_issue_ms']['p50'], counts['secp256k1_browser_presig_issue_p50_ms'])

  presig_tests_src = (root / 'tests/test_secp256k1_presignatures.py').read_text(encoding='utf-8')
  presig_test_count = len(re.findall(r'^\s*def test_', presig_tests_src, re.MULTILINE))
  _assert_equal('secp256k1_presignature_unit_tests', presig_test_count, counts['secp256k1_presignature_unit_tests'])

  custody = load_json(root / 'experiments/device-custody-browser/evidence/browser-results.json')
  _assert_equal('p3_05_passed', custody['passed'], True)
  _assert_equal('p3_05_report_secret_free', custody['report_secret_free'], True)
  _assert_equal('p3_05_browser_cases', len(custody['cases']), counts['p3_05_browser_cases'])
  _assert_equal('p3_05_trace_events', custody['trace_validation']['event_count'], counts['p3_05_trace_events'])
  _assert_equal('p3_05_sessions', custody['trace_validation']['session_count'], counts['p3_05_sessions'])
  _assert_equal('p3_05_max_generation', custody['trace_validation']['max_generation'], counts['p3_05_max_generation'])
  _assert_equal('p3_05_secret_needles_checked', custody['report_secret_needles_checked'], counts['p3_05_secret_needles_checked'])
  _assert_equal(
      'p3_05_planted_leaks_detected',
      custody['cases']['secret_leakage_audit']['planted_leaks_detected'],
      counts['p3_05_planted_leaks_detected'],
  )

  services = load_json(root / 'experiments/services-comparison/evidence/run.json')
  vectors = load_json(root / 'experiments/services-comparison/vectors.json')
  _assert_equal('p3_07_verus_model_verified', services['baseline']['verified'], counts['p3_07_verus_model_verified'])
  _assert_equal('p3_07_verus_model_errors', services['baseline']['errors'], counts['p3_07_verus_model_errors'])
  _assert_equal('p3_07_verus_executable_verified', services['executable_baseline']['verified'], counts['p3_07_verus_executable_verified'])
  _assert_equal('p3_07_verus_executable_errors', services['executable_baseline']['errors'], counts['p3_07_verus_executable_errors'])
  mutations = services['mutations']
  _assert_equal('p3_07_verus_mutations_total', len(mutations), counts['p3_07_verus_mutations_total'])
  _assert_equal('p3_07_verus_mutations_detected', sum(1 for m in mutations if m.get('detected') is True), counts['p3_07_verus_mutations_detected'])
  _assert_equal('p3_07_signing_vectors', len(vectors['signing_vectors']), counts['p3_07_signing_vectors'])
  _assert_equal('p3_07_recovery_vectors', len(vectors['recovery_vectors']), counts['p3_07_recovery_vectors'])
  _assert_equal('p3_07_tezos_encoding_vectors', len(vectors['tezos_encoding_vectors']), counts['p3_07_tezos_encoding_vectors'])

  recovery_run = load_json(root / 'experiments/recovery-model/evidence/run.json')
  signing_run = load_json(root / 'experiments/signing-approval-model/evidence/run.json')
  _assert_equal('recovery_tlc_distinct_states', _extract_distinct_states(root / 'experiments/recovery-model/evidence/baseline.txt'), counts['recovery_tlc_distinct_states'])
  _assert_equal('recovery_tlc_case_files', len(recovery_run['files']), counts['recovery_tlc_case_files'])
  _assert_equal('signing_approval_tlc_distinct_states', _extract_distinct_states(root / 'experiments/signing-approval-model/evidence/baseline.txt'), counts['signing_approval_tlc_distinct_states'])
  _assert_equal('signing_approval_tlc_case_files', len(signing_run['files']), counts['signing_approval_tlc_case_files'])


def check_gate_invariants(root: Path, manifest: dict[str, Any], readme_text: str) -> None:
  if manifest.get('g5_audit_required') is not True:
    raise ValueError('G5 independent cryptographic audit requirement must remain true')

  verdict = manifest.get('verdict')
  if verdict != 'blocked':
    raise ValueError('G3 verdict must remain "blocked" until hardware, specialist review, audit, and owner sign-off exist')
  if manifest.get('owner_signoff') != 'pending' or manifest.get('owner_signoff_evidence') is not None:
    raise ValueError('owner_signoff must remain "pending" with null evidence while G3 is blocked')
  if manifest.get('phase4_custody_tickets_unblocked') is not False:
    raise ValueError('Phase 4 custody-dependent tickets cannot be unblocked while G3 is blocked')

  artifacts = manifest.get('artifacts', {})
  key_types = manifest.get('key_types')
  if not isinstance(key_types, dict):
    raise TypeError('manifest.key_types must be a mapping')

  for key_name in REQUIRED_KEY_TYPES:
    entry = key_types[key_name]
    status = entry.get('production_gate_status')
    if status not in VALID_PRODUCTION_GATE_STATUSES:
      raise ValueError(f'{key_name}.production_gate_status {status!r} must be one of {sorted(VALID_PRODUCTION_GATE_STATUSES)}')
    if status == 'admitted':
      raise ValueError(f'{key_name} cannot be admitted while G3 is blocked')
    if entry.get('tier') not in VALID_KEY_TIERS or entry.get('tier') != EXPECTED_KEY_TIERS[key_name]:
      raise ValueError(f'{key_name}.tier must be {EXPECTED_KEY_TIERS[key_name]!r}')
    if entry.get('chains') != EXPECTED_KEY_CHAINS[key_name]:
      raise ValueError(f'{key_name}.chains must be {EXPECTED_KEY_CHAINS[key_name]!r}')
    if entry.get('l2_refresh_status') not in VALID_L2_REFRESH_STATUSES:
      raise ValueError(f'{key_name}.l2_refresh_status invalid: {entry.get("l2_refresh_status")!r}')
    if key_name != 'ed25519_floor' and entry.get('l2_refresh_status') != 'unavailable':
      raise ValueError(f'{key_name} does not have verified L2 share refresh and must remain unavailable')

    recommendation = entry.get('recommendation')
    if recommendation == 'admit' and status != 'admitted':
      raise ValueError(f'{key_name} cannot recommend "admit" while production_gate_status is {status!r}')
    if recommendation not in VALID_RECOMMENDATIONS:
      raise ValueError(
          f'{key_name}.recommendation {recommendation!r} must be one of {sorted(VALID_RECOMMENDATIONS)}'
      )

    open_blockers = entry.get('open_blockers')
    if status == 'blocked' and (not isinstance(open_blockers, list) or not open_blockers):
      raise ValueError(f'{key_name} has production_gate_status="blocked" and must list non-empty open_blockers')

    _validate_committed_key_evidence(root, key_name, entry, artifacts)

  # Prerequisites must remain open while G3 is blocked.
  prereqs = manifest.get('prerequisite_gates', {})
  for gate in REQUIRED_PREREQUISITES:
    gentry = prereqs.get(gate)
    if not isinstance(gentry, dict) or gentry.get('status') != 'open' or gentry.get('evidence') is not None:
      raise ValueError(f'Prerequisite {gate} must remain open with null evidence while G3 is blocked')

  # Architecture decisions must remain open and match docs/program/owners.md.
  owners_statuses = _parse_owners_question_statuses(root / 'docs/program/owners.md')
  decisions = manifest.get('architecture_decisions', {})
  for qid in REQUIRED_DECISIONS:
    dentry = decisions.get(qid)
    if not isinstance(dentry, dict) or dentry.get('status') != 'open' or dentry.get('evidence') is not None:
      raise ValueError(f'Architecture decision {qid} must remain open with null evidence while G3 is blocked')
    if owners_statuses.get(qid) != 'open':
      raise ValueError(f'Architecture decision {qid} status does not match docs/program/owners.md ({owners_statuses.get(qid)!r})')

  # Owned tz4 accounts are in scope by owner decision (#16, #129), never recommended for deferral.
  if str(key_types['tezos_tz4'].get('recommendation', '')).startswith('defer'):
    raise ValueError('tezos_tz4 is in scope by owner decision (2026-12-26, #16/#129) and cannot recommend deferral')
  q28_rec = str(decisions['Q-28'].get('recommendation', '')).lower()
  if 'defer' in q28_rec or 'in scope' not in q28_rec or 'not admitted' not in q28_rec:
    raise ValueError('Q-28 recommendation must reflect tz4 in scope by owner decision, not admitted (no deferral)')
  if 'In scope by owner decision on 26 December 2026, not admitted' not in readme_text:
    raise ValueError('README Q-28 summary must reflect tz4 in scope by owner decision, not admitted')

  # Default Tezos account recommendation must be tz1 and pending owner decision.
  default_tz = manifest.get('default_tezos_account_recommendation')
  if default_tz != 'tz1':
    raise ValueError(f'Default Tezos account recommendation must be "tz1", got {default_tz!r}')
  if manifest.get('default_tezos_account_status') != 'recommended_pending_owner_decision':
    raise ValueError('default_tezos_account_status must remain "recommended_pending_owner_decision" while Q-27 is open')
  q27_rec = str(decisions['Q-27'].get('recommendation', ''))
  if not (q27_rec == default_tz or q27_rec.startswith(f'{default_tz} ')):
    raise ValueError(f'Default Tezos account recommendation {default_tz!r} contradicts Q-27 recommendation {q27_rec!r}')


def _parse_markdown_table(readme_text: str, heading: str) -> list[list[str]]:
  lines = readme_text.splitlines()
  in_section = False
  rows: list[list[str]] = []
  for line in lines:
    if line.startswith('## '):
      if in_section:
        break
      in_section = line.strip().startswith(heading)
      continue
    if not in_section:
      continue
    stripped = line.strip()
    if not stripped.startswith('|'):
      continue
    cells = [cell.strip() for cell in stripped.strip('|').split('|')]
    if all(re.fullmatch(r':?-+:?', cell) for cell in cells):
      continue
    rows.append(cells)
  return rows[1:] if len(rows) > 1 else []


def check_readme_sync(manifest: dict[str, Any], readme_text: str) -> None:
  # 1. Exact verdict & owner sign-off blockquote line.
  expected_verdict_line = (
      f'> **Current G3 Verdict: `{manifest["verdict"].upper()}`** '
      f'(owner sign-off: **{manifest["owner_signoff"]}**; '
      f'issue #32 and `Q-27` remain **{manifest["architecture_decisions"]["Q-27"]["status"].title()}**).'
  )
  if expected_verdict_line not in readme_text.splitlines():
    raise ValueError(f'README verdict/sign-off line out of sync; expected exact line: {expected_verdict_line}')

  # 2. Section 1 per-key admission table.
  key_rows = _parse_markdown_table(readme_text, '## 1.')
  key_row_map: dict[str, list[str]] = {}
  for cells in key_rows:
    if len(cells) < 7:
      continue
    for key_name, prefix in README_KEY_PREFIXES.items():
      if cells[0].startswith(prefix):
        key_row_map[key_name] = cells
        break

  for key_name in REQUIRED_KEY_TYPES:
    if key_name not in key_row_map:
      raise ValueError(f'README key table missing row for {key_name}')
    cells = key_row_map[key_name]
    entry = manifest['key_types'][key_name]
    if cells[0] != README_KEY_CELLS[key_name]:
      raise ValueError(f'README key/chains cell for {key_name} out of sync: {cells[0]!r}')
    if cells[1] != README_TIER_CELLS[entry['tier']]:
      raise ValueError(f'README tier cell for {key_name} out of sync: {cells[1]!r}')
    if entry.get('pinned_crate') is not None and entry.get('pinned_version') is not None:
      expected_pin = f'`{entry["pinned_crate"]} {entry["pinned_version"]}`'
      if expected_pin not in cells[2]:
        raise ValueError(f'README pinned cell for {key_name} must cite {expected_pin}')
    elif key_name in UNSELECTED_PIN_README_CELLS and cells[2] != UNSELECTED_PIN_README_CELLS[key_name]:
      raise ValueError(f'README unselected implementation cell for {key_name} out of sync: {cells[2]!r}')
    if not cells[4].startswith(L2_README_PREFIXES[entry['l2_refresh_status']]):
      raise ValueError(f'README L2 cell for {key_name} out of sync: {cells[4]!r}')
    expected_rec = RECOMMENDATION_README_PHRASES[entry['recommendation']]
    if expected_rec not in cells[5]:
      raise ValueError(f'README recommendation cell for {key_name} out of sync: {cells[5]!r}')
    if not cells[6].startswith(STATUS_README_PREFIXES[entry['production_gate_status']]):
      raise ValueError(f'README status cell for {key_name} out of sync: {cells[6]!r}')

  # 3. Section 2 default Tezos account recommendation & Q-27 status.
  default_tz = manifest['default_tezos_account_recommendation']
  q27_status = manifest['architecture_decisions']['Q-27']['status'].title()
  if f'**Recommendation: `{default_tz}`' not in readme_text or f'(`Q-27` remains **{q27_status}**)' not in readme_text:
    raise ValueError(f'README Section 2 must recommend `{default_tz}` with Q-27 status {q27_status!r}')

  # 4. Section 3 architecture decision statuses (Q-06, Q-08, Q-09, Q-28).
  for qid in ('Q-06', 'Q-08', 'Q-09', 'Q-28'):
    expected_status = manifest['architecture_decisions'][qid]['status'].title()
    pattern = re.compile(rf'^- \*\*[^\n]+`{re.escape(qid)}`[^\n]+— {re.escape(expected_status)}\*\*:$', re.MULTILINE)
    if not pattern.search(readme_text):
      raise ValueError(f'README Section 3 status for {qid} out of sync; expected "— {expected_status}**:"')

  # 5. Section 4 prerequisite gate table (G1, G2, C2, C3).
  gate_rows = _parse_markdown_table(readme_text, '## 4.')
  gate_row_map = {
      gate: cells
      for cells in gate_rows
      if len(cells) >= 4
      for gate in REQUIRED_PREREQUISITES
      if cells[0].startswith(f'**{gate}**')
  }
  for gate in REQUIRED_PREREQUISITES:
    if gate not in gate_row_map:
      raise ValueError(f'README Section 4 table missing row for prerequisite {gate}')
    expected_cell = f'**{manifest["prerequisite_gates"][gate]["status"].title()}**'
    if gate_row_map[gate][1] != expected_cell:
      raise ValueError(
          f'README Section 4 status for {gate} out of sync: expected {expected_cell!r}, got {gate_row_map[gate][1]!r}'
      )

  # 6. Per-section & per-row published numeric counts (no brittle prose coupling).
  c = manifest['empirical_counts']
  if '926,541.7' in readme_text:
    raise ValueError('README count/metric out of sync: stale 926,541.7 ms alpha setup value present')

  def _extract_section(prefix: str) -> str:
    lines = readme_text.splitlines()
    collecting = False
    collected: list[str] = []
    for line in lines:
      if line.startswith('## '):
        if collecting:
          break
        collecting = line.strip().startswith(prefix)
      if collecting:
        collected.append(line)
    return '\n'.join(collected)

  header_block = readme_text.split('## 1.', 1)[0]
  sec2 = _extract_section('## 2.')
  sec3 = _extract_section('## 3.')
  sec5 = _extract_section('## 5.')
  ed_row = key_row_map['ed25519_floor']
  secp_row = key_row_map['secp256k1_floor']
  g2_row = gate_row_map['G2']
  c3_row = gate_row_map['C3']
  p3_05_rows = [cells for cells in gate_rows if len(cells) >= 4 and cells[0].startswith('**P3-05**')]
  if not p3_05_rows:
    raise ValueError('README Section 4 table missing row for P3-05')
  p3_05_row = p3_05_rows[0]

  scoped_checks: tuple[tuple[str, str, tuple[str, ...]], ...] = (
      (
          'verdict header',
          header_block,
          (
              f'{c["secp256k1_browser_setup_total_ms"]:,.1f} ms',
              f'{c["secp256k1_browser_ethereum_sign_p50_ms"]:,.1f} ms Ethereum',
              f'{c["secp256k1_browser_base_sign_p50_ms"]:,.1f} ms Base',
          ),
      ),
      (
          'Section 1 Ed25519 row',
          ed_row[3],
          (
              f'{c["p3_01_ed25519_dkg_median_us"] / 1000:.2f} ms',
              f'{c["p3_01_ed25519_dkg_samples"]} samples',
              f'{c["ed25519_browser_samples"]} samples',
              f'DKG p50 {c["ed25519_browser_solana_dkg_p50_ms"]:.1f} ms',
              f'sign p50 {c["ed25519_browser_solana_sign_p50_ms"]:.1f} ms',
          ),
      ),
      (
          'Section 1 secp256k1 evidence cell',
          secp_row[3],
          (
              f'{c["secp256k1_browser_samples"]} samples',
              f'{c["secp256k1_browser_setup_total_ms"]:,.1f} ms',
              f'{c["secp256k1_browser_ethereum_sign_p50_ms"]:,.1f} ms ETH',
              f'{c["secp256k1_browser_base_sign_p50_ms"]:,.1f} ms Base',
              f'presig gen p50 {c["secp256k1_browser_presig_gen_p50_ms"]:,.1f} ms',
              f'presig issue p50 {c["secp256k1_browser_presig_issue_p50_ms"]:.1f} ms',
              f'{c["secp256k1_presignature_unit_tests"]} presignature',
          ),
      ),
      (
          'Section 1 secp256k1 blockers cell',
          secp_row[6],
          (f'{c["secp256k1_browser_setup_total_ms"]:,.1f} ms',),
      ),
      (
          'Section 2 default Tezos account',
          sec2,
          (
              f'{c["ed25519_browser_samples"]} measured',
              f'**{c["ed25519_browser_tezos_dkg_p50_ms"]:.1f} ms**',
              f'**{c["ed25519_browser_tezos_sign_p50_ms"]:.1f} ms**',
              f'{c["secp256k1_browser_setup_total_ms"]:,.1f} ms',
          ),
      ),
      (
          'Section 3 architecture decisions',
          sec3,
          (
              f'{c["p3_01_ed25519_dkg_median_us"] / 1000:.2f} ms',
              f'{c["p3_01_secp256k1_core_no_hd_bytes"]} B',
              f'{c["p3_01_secp256k1_aux_bytes"]:,} B',
              f'abstract model (`{c["p3_07_verus_model_verified"]} verified, {c["p3_07_verus_model_errors"]} errors`)',
              f'`state_machine.rs` (`{c["p3_07_verus_executable_verified"]} verified, {c["p3_07_verus_executable_errors"]} errors`)',
              f'**{c["p3_07_verus_mutations_detected"]}/{c["p3_07_verus_mutations_total"]}**',
              f'**{c["p3_07_signing_vectors"]}** signing',
              f'**{c["p3_07_recovery_vectors"]}** recovery',
              f'**{c["p3_07_tezos_encoding_vectors"]}** cases',
          ),
      ),
      (
          'Section 4 G2 row',
          g2_row[2],
          (
              f'{c["obligations_frozen"]} obligations',
              f'**{c["recovery_tlc_distinct_states"]}** distinct states',
              f'**{c["recovery_tlc_case_files"]}** case files',
              f'**{c["signing_approval_tlc_distinct_states"]:,}** distinct states',
              f'**{c["signing_approval_tlc_case_files"]}** case files',
              f'**{c["p3_07_verus_model_verified"]}** verified',
              f'**{c["p3_07_verus_mutations_detected"]}/{c["p3_07_verus_mutations_total"]}** mutations caught',
          ),
      ),
      (
          'Section 4 C3 row',
          c3_row[2],
          (
              f'Ed25519 ({c["ed25519_browser_samples"]} samples)',
              f'secp256k1 ({c["secp256k1_browser_samples"]} samples)',
          ),
      ),
      (
          'Section 4 P3-05 row',
          p3_05_row[2],
          (
              f'**{c["p3_05_browser_cases"]}** test cases passed',
              f'**{c["p3_05_trace_events"]}** trace events',
              f'**{c["p3_05_sessions"]}** sessions',
              f'**{c["p3_05_max_generation"]}** generations',
              f'**{c["p3_05_secret_needles_checked"]}** secret needles',
              f'**{c["p3_05_planted_leaks_detected"]}/{c["p3_05_planted_leaks_detected"]}** planted leaks',
          ),
      ),
      (
          'Section 5 required actions',
          sec5,
          (
              f'`{c["secp256k1_browser_setup_total_ms"]:,.1f} ms`',
              f'`{c["secp256k1_browser_ethereum_sign_p50_ms"]:,.1f} ms` ETH',
              f'`{c["secp256k1_browser_base_sign_p50_ms"]:,.1f} ms` Base',
          ),
      ),
  )
  for scope, text, tokens in scoped_checks:
    for token in tokens:
      if not re.search(rf'(?<![0-9,]){re.escape(token)}(?![0-9.])', text):
        raise ValueError(f'README count/metric out of sync in {scope}: missing {token!r}')


def verify_g3_packet(root: Path = ROOT, packet_dir: Path | None = None) -> None:
  directory = packet_dir if packet_dir is not None else root / 'docs/program/g3-review'
  manifest = load_json(directory / 'manifest.json')
  readme_text = (directory / 'README.md').read_text(encoding='utf-8')
  check_artifacts(root, manifest)
  check_lockfile_versions_and_advisories(root, manifest, readme_text)
  check_empirical_counts(root, manifest)
  check_gate_invariants(root, manifest, readme_text)
  check_readme_sync(manifest, readme_text)


def main() -> int:
  try:
    verify_g3_packet(ROOT)
  except (KeyError, OSError, TypeError, ValueError) as exc:
    print(f'G3 review packet verification FAILED: {exc}', file=sys.stderr)
    return 1
  print('G3 review packet artifacts, lockfile versions, evidence links, counts, and consistency checks pass')
  return 0


if __name__ == '__main__':
  raise SystemExit(main())
