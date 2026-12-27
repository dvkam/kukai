from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CHECK_G3_PATH = ROOT / 'scripts/check-g3-review.py'

_SPEC = importlib.util.spec_from_file_location('check_g3_review', CHECK_G3_PATH)
assert _SPEC is not None and _SPEC.loader is not None
g3 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(g3)


class G3ReviewPacketTests(unittest.TestCase):
  def _load_manifest(self) -> dict[str, Any]:
    return json.loads((ROOT / 'docs/program/g3-review/manifest.json').read_text(encoding='utf-8'))

  def _run_with_mutated_packet(self, mutator=None, readme_mutator=None) -> None:
    with tempfile.TemporaryDirectory() as tmp:
      packet_dir = Path(tmp) / 'g3-review'
      packet_dir.mkdir(parents=True, exist_ok=True)
      manifest = self._load_manifest()
      if mutator is not None:
        mutator(manifest)
      (packet_dir / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
      readme_text = (ROOT / 'docs/program/g3-review/README.md').read_text(encoding='utf-8')
      if readme_mutator is not None:
        readme_text = readme_mutator(readme_text)
      (packet_dir / 'README.md').write_text(readme_text, encoding='utf-8')
      g3.verify_g3_packet(ROOT, packet_dir)

  def _copy_required_lockfiles(self, tmp_root: Path, manifest: dict[str, Any]) -> None:
    lock_paths = {lock_rel for lock_rel, _, _ in g3.LOCKFILE_ADVISORY_CHECKS} | {
        entry['lockfile']
        for entry in manifest['key_types'].values()
        if entry.get('lockfile') is not None
    }
    for rel in lock_paths:
      dst = tmp_root / rel
      dst.parent.mkdir(parents=True, exist_ok=True)
      shutil.copyfile(ROOT / rel, dst)

  def _copy_gate_files(self, tmp_root: Path) -> None:
    for rel in (
        'docs/program/owners.md',
        'experiments/ed25519-signing/Cargo.lock',
        'experiments/ed25519-signing/browser/evidence/latency-2026-11-25.json',
        'experiments/ed25519-signing/exit/evidence/run.json',
        'experiments/secp256k1-signing/Cargo.lock',
        'experiments/secp256k1-signing/browser/evidence/latency-2026-12-25.json',
        'experiments/secp256k1-signing/exit/evidence/namespace-2026-12-25.json',
        'experiments/secp256k1-signing/exit/evidence/threshold-namespace-run.json',
        'experiments/secp256k1-signing/exit/evidence/tz2-local-namespace.json',
    ):
      dst = tmp_root / rel
      dst.parent.mkdir(parents=True, exist_ok=True)
      shutil.copyfile(ROOT / rel, dst)

  def test_committed_g3_review_packet_passes(self) -> None:
    g3.verify_g3_packet(ROOT)

  def test_frequently_edited_program_docs_are_not_pinned(self) -> None:
    manifest = self._load_manifest()
    for unpinned in (
        'docs/program/decisions.md',
        'docs/program/owners.md',
        'docs/program/poc-scope.md',
        'docs/program/v1-done.md',
    ):
      self.assertNotIn(unpinned, manifest['artifacts'])

  def test_non_brittle_prose_rewording_still_passes(self) -> None:
    def reword(readme: str) -> str:
      self.assertIn('single-observation', readme)
      return readme.replace('single-observation', 'single-run')

    self._run_with_mutated_packet(readme_mutator=reword)

  def test_artifact_digest_mismatch_fails(self) -> None:
    def mutate(manifest: dict[str, Any]) -> None:
      manifest['artifacts']['docs/program/program-plan-v0.5.1.md'] = '0' * 64

    with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
      self._run_with_mutated_packet(mutate)

  def test_missing_artifact_fails(self) -> None:
    def mutate(manifest: dict[str, Any]) -> None:
      manifest['artifacts']['docs/program/nonexistent-g3-file.md'] = '0' * 64

    with self.assertRaisesRegex(ValueError, 'Missing cited artifact'):
      self._run_with_mutated_packet(mutate)

  def test_drifted_empirical_count_fails(self) -> None:
    for field in (
        'p3_01_tests_total',
        'p3_01_tests_passed',
        'p3_01_secp256k1_core_no_hd_bytes',
        'p3_01_secp256k1_aux_bytes',
        'secp256k1_presignature_unit_tests',
        'p3_05_secret_needles_checked',
    ):
      with self.subTest(field=field):
        def mutate(manifest: dict[str, Any], key: str = field) -> None:
          manifest['empirical_counts'][key] = 999

        with self.assertRaisesRegex(ValueError, field):
          self._run_with_mutated_packet(mutate)

  def test_unknown_recommendations_and_iphone_or_review_claims_rejected(self) -> None:
    for bad_rec in ('admitted', 'out_of_scope'):
      with self.subTest(bad_rec=bad_rec):
        def mutate_rec(manifest: dict[str, Any], rec: str = bad_rec) -> None:
          manifest['key_types']['tezos_tz4']['recommendation'] = rec

        with self.assertRaisesRegex(ValueError, 'recommendation'):
          self._run_with_mutated_packet(mutate_rec)

    for unrun_field in ('iphone_measured', 'independent_review_booked'):
      with self.subTest(unrun_field=unrun_field):
        def mutate_unrun(manifest: dict[str, Any], field: str = unrun_field) -> None:
          manifest['key_types']['ed25519_floor'][field] = True

        with self.assertRaisesRegex(ValueError, 'must remain false with null evidence'):
          self._run_with_mutated_packet(mutate_unrun)

  def test_fabricated_g3_pass_reusing_cargo_lock_fails(self) -> None:
    def mutate(manifest: dict[str, Any]) -> None:
      bogus = 'experiments/minimum-keys-admission/Cargo.lock'
      manifest['verdict'] = 'pass'
      manifest['owner_signoff'] = 'accepted'
      manifest['owner_signoff_evidence'] = bogus
      manifest['phase4_custody_tickets_unblocked'] = True
      for gate in manifest['prerequisite_gates'].values():
        gate['status'] = 'passed'
        gate['evidence'] = bogus

    with self.assertRaisesRegex(ValueError, 'must remain "blocked"'):
      self._run_with_mutated_packet(mutate)

  def test_mixed_case_admitted_status_rejected(self) -> None:
    def mutate(manifest: dict[str, Any]) -> None:
      manifest['key_types']['tezos_tz4']['production_gate_status'] = 'Admitted'

    with self.assertRaisesRegex(ValueError, 'production_gate_status'):
      self._run_with_mutated_packet(mutate)

  def test_empty_open_blockers_on_blocked_key_rejected(self) -> None:
    def mutate(manifest: dict[str, Any]) -> None:
      manifest['key_types']['ed25519_floor']['open_blockers'] = []

    with self.assertRaisesRegex(ValueError, 'must list non-empty open_blockers'):
      self._run_with_mutated_packet(mutate)

  def test_recommend_admit_on_non_admitted_key_rejected(self) -> None:
    def mutate(manifest: dict[str, Any]) -> None:
      manifest['key_types']['ed25519_floor']['recommendation'] = 'admit'

    with self.assertRaisesRegex(ValueError, 'cannot recommend "admit"'):
      self._run_with_mutated_packet(mutate)

  def test_nulling_expected_pinned_crate_or_version_fails(self) -> None:
    def mutate(manifest: dict[str, Any]) -> None:
      manifest['key_types']['secp256k1_floor']['pinned_crate'] = None
      manifest['key_types']['secp256k1_floor']['pinned_version'] = None

    with self.assertRaisesRegex(ValueError, 'must pin'):
      self._run_with_mutated_packet(mutate)

  def test_made_up_library_version_fails_against_cargo_lock(self) -> None:
    def mutate(manifest: dict[str, Any]) -> None:
      manifest['key_types']['secp256k1_floor']['pinned_version'] = '9.9.9'
      manifest['key_types']['secp256k1_floor']['pinned_implementation'] = 'cggmp24 9.9.9'

    with self.assertRaisesRegex(ValueError, 'does not match'):
      self._run_with_mutated_packet(mutate)

  def test_pinned_implementation_rejects_prerelease_suffix_on_stable_pin(self) -> None:
    def mutate(manifest: dict[str, Any]) -> None:
      manifest['key_types']['secp256k1_floor']['pinned_implementation'] = 'cggmp24 0.7.0-alpha.3'

    with self.assertRaisesRegex(ValueError, 'must match exact version token'):
      self._run_with_mutated_packet(mutate)

  def test_affected_cggmp24_lockfile_without_advisories_fails(self) -> None:
    for lock_rel in (
        'experiments/secp256k1-signing/Cargo.lock',
        'experiments/minimum-keys-admission/Cargo.lock',
    ):
      with self.subTest(lock_rel=lock_rel), tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        manifest = self._load_manifest()
        self._copy_required_lockfiles(tmp_root, manifest)
        lock_dst = tmp_root / lock_rel
        original = lock_dst.read_text(encoding='utf-8')
        downgraded = original.replace(
            'name = "cggmp24"\nversion = "0.7.0"',
            'name = "cggmp24"\nversion = "0.7.0-alpha.3"',
            1,
        )
        self.assertNotEqual(original, downgraded)
        lock_dst.write_text(downgraded, encoding='utf-8')
        if lock_rel == 'experiments/secp256k1-signing/Cargo.lock':
          manifest['key_types']['secp256k1_floor']['pinned_version'] = '0.7.0-alpha.3'
          manifest['key_types']['secp256k1_floor']['pinned_implementation'] = 'cggmp24 0.7.0-alpha.3'
          manifest['key_types']['tezos_tz2']['pinned_version'] = '0.7.0-alpha.3'
          manifest['key_types']['tezos_tz2']['pinned_implementation'] = 'cggmp24 0.7.0-alpha.3'
        readme_text = (ROOT / 'docs/program/g3-review/README.md').read_text(encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'GHSA-8rvc-c42h-gjmq'):
          g3.check_lockfile_versions_and_advisories(tmp_root, manifest, readme_text)

  def test_evm_reconstruction_and_threshold_exit_mutations_rejected(self) -> None:
    # 1. Reconstruction chains set to "not verified".
    with tempfile.TemporaryDirectory() as tmp:
      tmp_root = Path(tmp)
      self._copy_gate_files(tmp_root)
      manifest = self._load_manifest()
      rel = 'experiments/secp256k1-signing/exit/evidence/namespace-2026-12-25.json'
      data = json.loads((tmp_root / rel).read_text(encoding='utf-8'))
      data['cases']['chain_1'] = 'not verified'
      data['cases']['chain_8453'] = 'not verified'
      text = json.dumps(data)
      (tmp_root / rel).write_text(text, encoding='utf-8')
      manifest['artifacts'][rel] = hashlib.sha256(text.encode('utf-8')).hexdigest()
      readme = (ROOT / 'docs/program/g3-review/README.md').read_text(encoding='utf-8')
      with self.assertRaisesRegex(ValueError, 'does not establish secp256k1 reconstruction exit'):
        g3.check_gate_invariants(tmp_root, manifest, readme)

    # 2. Threshold chains set to "not verified".
    with tempfile.TemporaryDirectory() as tmp:
      tmp_root = Path(tmp)
      self._copy_gate_files(tmp_root)
      manifest = self._load_manifest()
      rel = 'experiments/secp256k1-signing/exit/evidence/threshold-namespace-run.json'
      data = json.loads((tmp_root / rel).read_text(encoding='utf-8'))
      data['cases']['chain_1'] = 'not verified'
      data['cases']['chain_8453'] = 'not verified'
      text = json.dumps(data)
      (tmp_root / rel).write_text(text, encoding='utf-8')
      manifest['artifacts'][rel] = hashlib.sha256(text.encode('utf-8')).hexdigest()
      readme = (ROOT / 'docs/program/g3-review/README.md').read_text(encoding='utf-8')
      with self.assertRaisesRegex(ValueError, 'without key reconstruction'):
        g3.check_gate_invariants(tmp_root, manifest, readme)

    # 3. Replacing threshold file with reconstruction output rejected.
    with tempfile.TemporaryDirectory() as tmp:
      tmp_root = Path(tmp)
      self._copy_gate_files(tmp_root)
      manifest = self._load_manifest()
      recon_rel = 'experiments/secp256k1-signing/exit/evidence/namespace-2026-12-25.json'
      thresh_rel = 'experiments/secp256k1-signing/exit/evidence/threshold-namespace-run.json'
      recon_bytes = (tmp_root / recon_rel).read_bytes()
      (tmp_root / thresh_rel).write_bytes(recon_bytes)
      manifest['artifacts'][thresh_rel] = hashlib.sha256(recon_bytes).hexdigest()
      readme = (ROOT / 'docs/program/g3-review/README.md').read_text(encoding='utf-8')
      with self.assertRaisesRegex(ValueError, 'without key reconstruction'):
        g3.check_gate_invariants(tmp_root, manifest, readme)

  def test_substituting_dec24_browser_run_fails_empirical_counts(self) -> None:
    dec24 = 'experiments/secp256k1-signing/browser/evidence/latency-2026-12-24.json'
    dec24_sha = hashlib.sha256((ROOT / dec24).read_bytes()).hexdigest()

    def mutate(manifest: dict[str, Any]) -> None:
      manifest['artifacts'][dec24] = dec24_sha
      manifest['key_types']['secp256k1_floor']['evidence']['browser_wasm_measured'] = dec24

    with self.assertRaisesRegex(ValueError, 'secp256k1_browser_setup_total_ms'):
      self._run_with_mutated_packet(mutate)

  def test_readme_verdict_signoff_decisions_and_gates_cannot_contradict_manifest(self) -> None:
    cases = [
        (
            'verdict_line_pass',
            'Current G3 Verdict: `BLOCKED`',
            'Current G3 Verdict: `PASS` (was `BLOCKED`)',
            'README verdict/sign-off line out of sync',
        ),
        (
            'owner_signoff_accepted',
            'owner sign-off: **pending**',
            'owner sign-off: **accepted**',
            'README verdict/sign-off line out of sync',
        ),
        (
            'q27_decided',
            '(`Q-27` remains **Open**)',
            '(`Q-27` Decided by dvkam)',
            'README Section 2 must recommend',
        ),
        (
            'section3_q06_decided',
            'Key separation and derivation (`Q-06`, [P3-01](../../../experiments/minimum-keys-admission/README.md)) — Open**:',
            'Key separation and derivation (`Q-06`, [P3-01](../../../experiments/minimum-keys-admission/README.md)) — Decided**:',
            'README Section 3 status for Q-06 out of sync',
        ),
        (
            'section4_g1_passed',
            '| **G1** (audience, concept, quality targets) | **Open** |',
            '| **G1** (audience, concept, quality targets) | **Passed** |',
            'README Section 4 status for G1 out of sync',
        ),
        (
            'section4_c3_passed',
            '| **C3** (measured usability & latency) | **Open** |',
            '| **C3** (measured usability & latency) | **Passed** |',
            'README Section 4 status for C3 out of sync',
        ),
        (
            'tz4_unselected_pin_blst',
            'None selected (`blst 0.3.17` trusted-dealer reference only; [tz4 lock](../../../experiments/tz4-screen/Cargo.lock))',
            '`blst 9.9.9`',
            'README unselected implementation cell for tezos_tz4 out of sync',
        ),
        (
            'tz3_tier_flipped_to_floor',
            '| **Tezos `tz3`** (`P-256` / `Secp256r1`) | Optional |',
            '| **Tezos `tz3`** (`P-256` / `Secp256r1`) | **Floor** |',
            'README tier cell for tezos_tz3 out of sync',
        ),
        (
            'g2_mutation_count_drifted',
            '(**26** verified, **19/19** mutations caught)',
            '(**26** verified, **18/19** mutations caught)',
            'README count/metric out of sync',
        ),
        (
            'tz4_readme_defer_rejected',
            '**In scope by owner decision, not admitted**; no library without a dealer selected yet',
            '**Defer**',
            'README recommendation cell for tezos_tz4 out of sync',
        ),
        (
            'tz4_readme_admitted_rejected',
            '| **In scope by owner decision, not admitted**; no library without a dealer selected yet | **Blocked**:',
            '| **In scope by owner decision, not admitted**; no library without a dealer selected yet | **Admitted**:',
            'README status cell for tezos_tz4 out of sync',
        ),
        (
            'tz3_readme_default_rejected',
            '**Recommendation: `tz1`',
            '**Recommendation: `tz3`',
            'README Section 2 must recommend',
        ),
        (
            'secp256k1_readme_l2_verified_rejected',
            '| **Unavailable** (no production refresh; compromise requires L3 migration) |',
            '| **Verified** (no production refresh; compromise requires L3 migration) |',
            'README L2 cell for secp256k1_floor out of sync',
        ),
        (
            'secp_999_samples_rejected',
            'Chromium WASM all-participants run (10 samples:',
            'Chromium WASM all-participants run (999 samples:',
            'README count/metric out of sync in Section 1 secp256k1 evidence cell',
        ),
        (
            'tz1_999ms_dkg_rejected',
            'Tezos `tz1` DKG p50 is **6.8 ms**',
            'Tezos `tz1` DKG p50 is **999 ms**',
            'README count/metric out of sync in Section 2 default Tezos account',
        ),
        (
            'verus_7_errors_rejected',
            '`state_machine.rs` (`26 verified, 0 errors`)',
            '`state_machine.rs` (`26 verified, 7 errors`)',
            'README count/metric out of sync in Section 3 architecture decisions',
        ),
        (
            'stale_926541_setup_rejected',
            'single-observation all-participants browser setup (`582,198.0 ms`)',
            'single-observation all-participants browser setup (`926,541.7 ms`)',
            'stale 926,541.7 ms',
        ),
        (
            'prefix_110_samples_rejected',
            'Chromium WASM all-participants run (10 samples:',
            'Chromium WASM all-participants run (110 samples:',
            'README count/metric out of sync in Section 1 secp256k1 evidence cell',
        ),
        (
            'prefix_111_presig_rejected',
            '11 presignature metadata tests',
            '111 presignature metadata tests',
            'README count/metric out of sync in Section 1 secp256k1 evidence cell',
        ),
        (
            'prefix_117_obligations_rejected',
            'Frozen 17 obligations',
            'Frozen 117 obligations',
            'README count/metric out of sync in Section 4 G2 row',
        ),
        (
            'prefix_1582198_setup_rejected',
            'setup total was 582,198.0 ms',
            'setup total was 1,582,198.0 ms',
            'README count/metric out of sync in verdict header',
        ),
        (
            'swapped_eth_base_timings_rejected',
            '17,588.5 ms ETH / 17,355.6 ms Base',
            '17,355.6 ms ETH / 17,588.5 ms Base',
            'README count/metric out of sync in Section 1 secp256k1 evidence cell',
        ),
    ]
    for label, old, new, expected_error in cases:
      with self.subTest(label=label):
        def mutate_readme(readme: str, old_s: str = old, new_s: str = new) -> str:
          self.assertIn(old_s, readme)
          return readme.replace(old_s, new_s, 1)

        with self.assertRaisesRegex(ValueError, expected_error):
          self._run_with_mutated_packet(readme_mutator=mutate_readme)

  def test_q28_and_tz4_cannot_recommend_deferral(self) -> None:
    def mutate_tz4(manifest: dict[str, Any]) -> None:
      manifest['key_types']['tezos_tz4']['recommendation'] = 'defer'

    with self.assertRaisesRegex(ValueError, 'tezos_tz4 is in scope by owner decision'):
      self._run_with_mutated_packet(mutate_tz4)

    def mutate_q28(manifest: dict[str, Any]) -> None:
      manifest['architecture_decisions']['Q-28']['recommendation'] = 'Defer owned tz4 accounts'

    with self.assertRaisesRegex(ValueError, 'Q-28 recommendation must reflect tz4 in scope'):
      self._run_with_mutated_packet(mutate_q28)

  def test_blocked_tz4_cannot_be_default_account(self) -> None:
    def mutate(manifest: dict[str, Any]) -> None:
      manifest['default_tezos_account_recommendation'] = 'tz4'
      manifest['architecture_decisions']['Q-27']['recommendation'] = 'tz4'

    with self.assertRaisesRegex(ValueError, 'Default Tezos account recommendation must be "tz1"'):
      self._run_with_mutated_packet(mutate)

  def test_g5_audit_requirement_and_unsupported_l2_enforced(self) -> None:
    def drop_g5(manifest: dict[str, Any]) -> None:
      manifest['g5_audit_required'] = False

    with self.assertRaisesRegex(ValueError, 'G5 independent cryptographic audit'):
      self._run_with_mutated_packet(drop_g5)

    def fake_l2(manifest: dict[str, Any]) -> None:
      manifest['key_types']['secp256k1_floor']['l2_refresh_status'] = 'verified_poc'

    with self.assertRaisesRegex(ValueError, 'must remain unavailable'):
      self._run_with_mutated_packet(fake_l2)


if __name__ == '__main__':
  unittest.main()
