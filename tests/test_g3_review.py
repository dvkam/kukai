import contextlib
import copy
import importlib.util
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('g3_review', ROOT / 'scripts/check-g3-review.py')
assert SPEC is not None and SPEC.loader is not None
g3 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(g3)


class G3ReviewPacketTests(unittest.TestCase):
  def _load_manifest(self) -> dict:
    return json.loads((ROOT / 'docs/program/g3-review/manifest.json').read_text(encoding='utf-8'))

  def _run_with_mutated_manifest(self, mutator) -> None:
    with tempfile.TemporaryDirectory() as tmp:
      packet_dir = Path(tmp) / 'g3-review'
      shutil.copytree(ROOT / 'docs/program/g3-review', packet_dir)
      manifest = self._load_manifest()
      mutator(manifest)
      (packet_dir / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
      g3.verify_g3_packet(ROOT, packet_dir)

  def test_committed_g3_review_packet_passes(self) -> None:
    with contextlib.redirect_stdout(io.StringIO()):
      g3.main()

  def test_artifact_digest_mismatch_fails(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['artifacts']['docs/program/program-plan-v0.5.1.md'] = '0' * 64

    with self.assertRaisesRegex(ValueError, 'Artifact digest mismatch'):
      self._run_with_mutated_manifest(mutate)

  def test_missing_artifact_fails(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['artifacts']['experiments/nonexistent/evidence.json'] = 'a' * 64

    with self.assertRaisesRegex(ValueError, 'Cited artifact missing'):
      self._run_with_mutated_manifest(mutate)

  def test_omitted_required_exit_artifact_fails(self) -> None:
    def mutate(manifest: dict) -> None:
      del manifest['artifacts']['experiments/ed25519-signing/exit/evidence/run.json']

    with self.assertRaisesRegex(ValueError, 'Manifest missing required artifacts'):
      self._run_with_mutated_manifest(mutate)

  def test_drifted_empirical_count_fails(self) -> None:
    for field, bad_value in [
        ('p3_05_secret_needles_checked', 70),
        ('p3_07_verus_mutations_detected', 17),
        ('recovery_tlc_distinct_states', 142),
        ('signing_approval_tlc_distinct_states', 36704),
        ('ed25519_browser_samples', 199),
        ('secp256k1_browser_ethereum_sign_p50_ms', 2500.0),
    ]:
      with self.subTest(field=field):
        def mutate(manifest: dict, f: str = field, val: object = bad_value) -> None:
          manifest['empirical_counts'][f] = val

        with self.assertRaisesRegex(ValueError, field):
          self._run_with_mutated_manifest(mutate)

  def test_premature_pass_verdict_rejected(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['verdict'] = 'pass'

    with self.assertRaisesRegex(ValueError, 'cannot be "pass"'):
      self._run_with_mutated_manifest(mutate)

  def test_pass_verdict_rejected_when_architecture_decisions_open(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['verdict'] = 'pass'
      manifest['owner_signoff'] = 'accepted'
      for gate in ('G1', 'G2', 'C2', 'C3'):
        manifest['prerequisite_gates'][gate] = 'passed'
      for floor_key in ('ed25519_floor', 'secp256k1_floor'):
        entry = manifest['key_types'][floor_key]
        entry['production_gate_status'] = 'admitted'
        entry['open_blockers'] = []
        entry['critical_advisories'] = []
        entry['independent_review_booked'] = True
        entry['iphone_measured'] = True
        entry['browser_wasm_measured'] = True
        entry['offline_exit_verified'] = True

    with self.assertRaisesRegex(ValueError, 'open decisions'):
      self._run_with_mutated_manifest(mutate)

  def test_phase4_cannot_unblock_while_g3_blocked(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['phase4_custody_tickets_unblocked'] = True

    with self.assertRaisesRegex(ValueError, 'Phase 4 custody-dependent tickets'):
      self._run_with_mutated_manifest(mutate)

  def test_unsupported_l2_cannot_be_marked_passed(self) -> None:
    for key_name in ('secp256k1_floor', 'tezos_tz2', 'tezos_tz3', 'tezos_tz4'):
      with self.subTest(key_name=key_name):
        def mutate(manifest: dict, k: str = key_name) -> None:
          manifest['key_types'][k]['l2_refresh_status'] = 'passed'

        with self.assertRaisesRegex(ValueError, 'l2_refresh_status="unavailable"'):
          self._run_with_mutated_manifest(mutate)

  def test_g5_audit_requirement_cannot_be_dropped(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['g5_audit_required'] = False

    with self.assertRaisesRegex(ValueError, 'g5_audit_required=true'):
      self._run_with_mutated_manifest(mutate)

  def test_deferred_tezos_type_cannot_be_default(self) -> None:
    for tz_type in ('tz2', 'tz3', 'tz4', 'tz5'):
      with self.subTest(tz_type=tz_type):
        def mutate(manifest: dict, t: str = tz_type) -> None:
          manifest['default_tezos_account_recommendation'] = t

        with self.assertRaisesRegex(ValueError, 'cannot select a deferred key type'):
          self._run_with_mutated_manifest(mutate)

  def test_missing_key_type_rejected(self) -> None:
    def mutate(manifest: dict) -> None:
      key_types = copy.deepcopy(manifest['key_types'])
      del key_types['tezos_tz3']
      manifest['key_types'] = key_types

    with self.assertRaisesRegex(ValueError, 'missing required key types'):
      self._run_with_mutated_manifest(mutate)

  def test_optional_key_cannot_be_admitted_without_required_evidence(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['key_types']['tezos_tz2']['production_gate_status'] = 'admitted'

    with self.assertRaisesRegex(ValueError, 'tezos_tz2 cannot be marked admitted'):
      self._run_with_mutated_manifest(mutate)

  def test_floor_key_cannot_be_admitted_without_offline_exit(self) -> None:
    def mutate(manifest: dict) -> None:
      entry = manifest['key_types']['ed25519_floor']
      entry['production_gate_status'] = 'admitted'
      entry['open_blockers'] = []
      entry['critical_advisories'] = []
      entry['independent_review_booked'] = True
      entry['iphone_measured'] = True
      entry['browser_wasm_measured'] = True
      entry['offline_exit_verified'] = False

    with self.assertRaisesRegex(ValueError, 'ed25519_floor cannot be marked admitted'):
      self._run_with_mutated_manifest(mutate)

  def test_drifted_readme_published_count_fails(self) -> None:
    for old_text, bad_text in [
        ('200 samples', '199 samples'),
        ('36,705', '36,700'),
        ('17,953.6 ms ETH', '12,000.0 ms ETH'),
    ]:
      with self.subTest(old_text=old_text), tempfile.TemporaryDirectory() as tmp:
        packet_dir = Path(tmp) / 'g3-review'
        shutil.copytree(ROOT / 'docs/program/g3-review', packet_dir)
        readme_path = packet_dir / 'README.md'
        readme = readme_path.read_text(encoding='utf-8')
        self.assertIn(old_text, readme)
        readme_path.write_text(readme.replace(old_text, bad_text, 1), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'README count/metric out of sync'):
          g3.verify_g3_packet(ROOT, packet_dir)


if __name__ == '__main__':
  unittest.main()
