import contextlib
import copy
import hashlib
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

  def _run_with_mutated_packet(self, manifest_mutator=None, readme_mutator=None) -> None:
    with tempfile.TemporaryDirectory() as tmp:
      packet_dir = Path(tmp) / 'g3-review'
      shutil.copytree(ROOT / 'docs/program/g3-review', packet_dir)
      if manifest_mutator is not None:
        manifest = self._load_manifest()
        manifest_mutator(manifest)
        (packet_dir / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
      if readme_mutator is not None:
        readme_path = packet_dir / 'README.md'
        readme_path.write_text(readme_mutator(readme_path.read_text(encoding='utf-8')), encoding='utf-8')
      g3.verify_g3_packet(ROOT, packet_dir)

  def test_committed_g3_review_packet_passes(self) -> None:
    with contextlib.redirect_stdout(io.StringIO()):
      g3.main()

  def test_artifact_digest_mismatch_fails(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['artifacts']['docs/program/program-plan-v0.5.1.md'] = '0' * 64

    with self.assertRaisesRegex(ValueError, 'Artifact digest mismatch'):
      self._run_with_mutated_packet(mutate)

  def test_missing_artifact_fails(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['artifacts']['experiments/nonexistent/evidence.json'] = 'a' * 64

    with self.assertRaisesRegex(ValueError, 'Cited artifact missing'):
      self._run_with_mutated_packet(mutate)

  def test_omitted_required_exit_artifact_fails(self) -> None:
    def mutate(manifest: dict) -> None:
      del manifest['artifacts']['experiments/ed25519-signing/exit/evidence/run.json']

    with self.assertRaisesRegex(ValueError, 'Manifest missing required artifacts'):
      self._run_with_mutated_packet(mutate)

  def test_drifted_empirical_count_fails(self) -> None:
    for field, bad_value in [
        ('p3_05_secret_needles_checked', 71),
        ('p3_05_planted_leaks_detected', 7),
        ('p3_07_verus_mutations_detected', 18),
        ('recovery_tlc_distinct_states', 142),
        ('signing_approval_tlc_distinct_states', 36704),
        ('ed25519_browser_samples', 199),
        ('secp256k1_browser_ethereum_sign_p50_ms', 2500.0),
    ]:
      with self.subTest(field=field):
        def mutate(manifest: dict, f: str = field, val: object = bad_value) -> None:
          manifest['empirical_counts'][f] = val

        with self.assertRaisesRegex(ValueError, field):
          self._run_with_mutated_packet(mutate)

  def test_invented_g3_pass_with_label_flips_only_fails(self) -> None:
    def mutate_manifest(manifest: dict) -> None:
      manifest['verdict'] = 'pass'
      manifest['owner_signoff'] = 'accepted'
      for gate in ('G1', 'G2', 'C2', 'C3'):
        manifest['prerequisite_gates'][gate]['status'] = 'passed'
      for dec in manifest['architecture_decisions'].values():
        dec['status'] = 'decided'
      for floor_key in ('ed25519_floor', 'secp256k1_floor'):
        entry = manifest['key_types'][floor_key]
        entry['production_gate_status'] = 'admitted'
        entry['open_blockers'] = []
        entry['critical_advisories'] = []
        entry['independent_review_booked'] = True
        entry['iphone_measured'] = True

    def mutate_readme(readme: str) -> str:
      return readme.replace('`BLOCKED`', '`PASS`')

    with self.assertRaisesRegex(ValueError, 'requires an evidence file path'):
      self._run_with_mutated_packet(mutate_manifest, mutate_readme)

  def test_made_up_library_version_fails_against_cargo_lock(self) -> None:
    def mutate_version(manifest: dict) -> None:
      manifest['key_types']['secp256k1_floor']['pinned_version'] = '9.9.9'
      manifest['key_types']['secp256k1_floor']['pinned_implementation'] = 'cggmp24 9.9.9'

    with self.assertRaisesRegex(ValueError, 'does not match'):
      self._run_with_mutated_packet(mutate_version)

  def test_affected_cggmp24_lockfile_without_advisories_fails(self) -> None:
    with tempfile.TemporaryDirectory() as tmp:
      tmp_root = Path(tmp)
      manifest = self._load_manifest()
      for entry in manifest['key_types'].values():
        rel = entry.get('lockfile')
        if rel is not None:
          dst = tmp_root / rel
          dst.parent.mkdir(parents=True, exist_ok=True)
          shutil.copyfile(ROOT / rel, dst)

      lock_rel = 'experiments/secp256k1-signing/Cargo.lock'
      lock_path = tmp_root / lock_rel
      lock_src = lock_path.read_text(encoding='utf-8')
      self.assertIn('name = "cggmp24"\nversion = "0.7.0"', lock_src)
      vuln_lock = lock_src.replace(
          'name = "cggmp24"\nversion = "0.7.0"',
          'name = "cggmp24"\nversion = "0.7.0-alpha.3"',
          1,
      )
      lock_path.write_text(vuln_lock, encoding='utf-8')

      manifest['artifacts'][lock_rel] = hashlib.sha256(vuln_lock.encode('utf-8')).hexdigest()
      manifest['key_types']['secp256k1_floor']['pinned_version'] = '0.7.0-alpha.3'
      manifest['key_types']['secp256k1_floor']['pinned_implementation'] = 'cggmp24 0.7.0-alpha.3'
      manifest['key_types']['secp256k1_floor']['critical_advisories'] = []

      readme_text = (ROOT / 'docs/program/g3-review/README.md').read_text(encoding='utf-8')
      with self.assertRaisesRegex(ValueError, 'must list critical advisories'):
        g3.check_lockfile_versions_and_advisories(tmp_root, manifest, readme_text)

  def test_single_field_claims_without_evidence_fail(self) -> None:
    cases = [
        (
            'iphone_measured',
            lambda m: m['key_types']['ed25519_floor'].__setitem__('iphone_measured', True),
        ),
        (
            'independent_review_booked',
            lambda m: m['key_types']['ed25519_floor'].__setitem__('independent_review_booked', True),
        ),
        (
            'prerequisite_gates.G1',
            lambda m: m['prerequisite_gates']['G1'].__setitem__('status', 'passed'),
        ),
        (
            'architecture_decisions.Q-27',
            lambda m: m['architecture_decisions']['Q-27'].__setitem__('status', 'decided'),
        ),
        (
            'owner_signoff',
            lambda m: m.__setitem__('owner_signoff', 'accepted'),
        ),
    ]
    for label, mutator in cases:
      with self.subTest(label=label), self.assertRaisesRegex(ValueError, 'requires an evidence file path'):
        self._run_with_mutated_packet(mutator)

  def test_readme_default_tezos_and_key_table_tampering_fails(self) -> None:
    cases = [
        (
            'default_tz3',
            '**Recommendation: `tz1`',
            '**Recommendation: `tz3`',
            'default Tezos account recommendation out of sync',
        ),
        (
            'tz4_admitted',
            '| **Tezos `tz4`** (`BLS12-381` MinPk) | Optional | None selected (`blst 0.3.17` trusted-dealer reference only; [tz4 lock](../../../experiments/tz4-screen/Cargo.lock)) | P2-05 candidate screen rejected `threshold_crypto 0.4.0` (domain mismatch), Celo (BLS12-377, DKG removed), and ZenGo (GPL-3.0, MinSig). P3-04 isolated U025 reveal-with-proof (210 B), rogue-key/PoP resistance, `BLsk` little-endian byte order, `tz1 -> tz4` recipient transfer, and offline exit + 9 refusals ([P3-04](../../../experiments/tz4-screen/tz4-admission.md)). | **Unavailable** (no dealerless DKG) | **In scope by owner decision, not admitted**; no library without a dealer selected yet | **Blocked**:',
            '| **Tezos `tz4`** (`BLS12-381` MinPk) | Optional | None selected (`blst 0.3.17` trusted-dealer reference only; [tz4 lock](../../../experiments/tz4-screen/Cargo.lock)) | P2-05 candidate screen rejected `threshold_crypto 0.4.0` (domain mismatch), Celo (BLS12-377, DKG removed), and ZenGo (GPL-3.0, MinSig). P3-04 isolated U025 reveal-with-proof (210 B), rogue-key/PoP resistance, `BLsk` little-endian byte order, `tz1 -> tz4` recipient transfer, and offline exit + 9 refusals ([P3-04](../../../experiments/tz4-screen/tz4-admission.md)). | **Unavailable** (no dealerless DKG) | **In scope by owner decision, not admitted**; no library without a dealer selected yet | **Admitted**:',
            'G3 status for tezos_tz4 out of sync',
        ),
        (
            'secp256k1_l2_verified',
            '| **Unavailable** (no production refresh; compromise requires L3 migration) |',
            '| **Verified** (production refresh ready) |',
            'L2 refresh for secp256k1_floor out of sync',
        ),
    ]
    for name, old_text, bad_text, expected_err in cases:
      with self.subTest(name=name):
        def mutate_readme(readme: str, old: str = old_text, new: str = bad_text) -> str:
          self.assertIn(old, readme)
          return readme.replace(old, new, 1)

        with self.assertRaisesRegex(ValueError, expected_err):
          self._run_with_mutated_packet(readme_mutator=mutate_readme)

  def test_drifted_readme_published_count_fails(self) -> None:
    for old_text, bad_text in [
        ('200 samples', '199 samples'),
        ('36,705', '36,700'),
        ('17,588.5 ms ETH', '12,000.0 ms ETH'),
        ('**11/11** planted leaks caught', '**7/7** planted leaks caught'),
    ]:
      with self.subTest(old_text=old_text):
        def mutate_readme(readme: str, old: str = old_text, new: str = bad_text) -> str:
          self.assertIn(old, readme)
          return readme.replace(old, new, 1)

        with self.assertRaisesRegex(ValueError, 'README count/metric out of sync'):
          self._run_with_mutated_packet(readme_mutator=mutate_readme)

  def test_tz4_cannot_be_recommended_for_deferral(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['key_types']['tezos_tz4']['recommendation'] = 'defer'

    with self.assertRaisesRegex(ValueError, 'tezos_tz4 is in scope by owner decision'):
      self._run_with_mutated_packet(mutate)

  def test_premature_pass_verdict_rejected(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['verdict'] = 'pass'

    with self.assertRaisesRegex(ValueError, 'cannot be "pass"'):
      self._run_with_mutated_packet(mutate)

  def test_pass_verdict_rejected_when_architecture_decisions_open(self) -> None:
    dummy_evidence = 'docs/program/decisions.md'

    def mutate(manifest: dict) -> None:
      manifest['verdict'] = 'pass'
      manifest['owner_signoff'] = 'accepted'
      manifest['owner_signoff_evidence'] = dummy_evidence
      for gate in ('G1', 'G2', 'C2', 'C3'):
        manifest['prerequisite_gates'][gate] = {'status': 'passed', 'evidence': dummy_evidence}
      for floor_key in ('ed25519_floor', 'secp256k1_floor'):
        entry = manifest['key_types'][floor_key]
        entry['production_gate_status'] = 'admitted'
        entry['open_blockers'] = []
        entry['critical_advisories'] = []
        entry['independent_review_booked'] = True
        entry['iphone_measured'] = True
        entry['browser_wasm_measured'] = True
        entry['offline_exit_verified'] = True
        entry['evidence']['independent_review_booked'] = dummy_evidence
        entry['evidence']['iphone_measured'] = dummy_evidence

    with self.assertRaisesRegex(ValueError, 'open decisions'):
      self._run_with_mutated_packet(mutate)

  def test_phase4_cannot_unblock_while_g3_blocked(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['phase4_custody_tickets_unblocked'] = True

    with self.assertRaisesRegex(ValueError, 'Phase 4 custody-dependent tickets'):
      self._run_with_mutated_packet(mutate)

  def test_unsupported_l2_cannot_be_marked_passed(self) -> None:
    for key_name in ('secp256k1_floor', 'tezos_tz2', 'tezos_tz3', 'tezos_tz4'):
      with self.subTest(key_name=key_name):
        def mutate(manifest: dict, k: str = key_name) -> None:
          manifest['key_types'][k]['l2_refresh_status'] = 'passed'

        with self.assertRaisesRegex(ValueError, 'l2_refresh_status="unavailable"'):
          self._run_with_mutated_packet(mutate)

  def test_g5_audit_requirement_cannot_be_dropped(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['g5_audit_required'] = False

    with self.assertRaisesRegex(ValueError, 'g5_audit_required=true'):
      self._run_with_mutated_packet(mutate)

  def test_deferred_tezos_type_cannot_be_default(self) -> None:
    for tz_type in ('tz2', 'tz3', 'tz5'):
      with self.subTest(tz_type=tz_type):
        def mutate(manifest: dict, t: str = tz_type) -> None:
          manifest['default_tezos_account_recommendation'] = t

        with self.assertRaisesRegex(ValueError, 'cannot select a deferred key type'):
          self._run_with_mutated_packet(mutate)

  def test_missing_key_type_rejected(self) -> None:
    def mutate(manifest: dict) -> None:
      key_types = copy.deepcopy(manifest['key_types'])
      del key_types['tezos_tz3']
      manifest['key_types'] = key_types

    with self.assertRaisesRegex(ValueError, 'missing required key types'):
      self._run_with_mutated_packet(mutate)

  def test_optional_key_cannot_be_admitted_without_required_evidence(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['key_types']['tezos_tz2']['production_gate_status'] = 'admitted'

    with self.assertRaisesRegex(ValueError, 'tezos_tz2 cannot be marked admitted'):
      self._run_with_mutated_packet(mutate)

  def test_floor_key_cannot_be_admitted_without_offline_exit(self) -> None:
    dummy_evidence = 'docs/program/decisions.md'

    def mutate(manifest: dict) -> None:
      entry = manifest['key_types']['ed25519_floor']
      entry['production_gate_status'] = 'admitted'
      entry['open_blockers'] = []
      entry['critical_advisories'] = []
      entry['independent_review_booked'] = True
      entry['iphone_measured'] = True
      entry['browser_wasm_measured'] = True
      entry['offline_exit_verified'] = False
      entry['evidence']['independent_review_booked'] = dummy_evidence
      entry['evidence']['iphone_measured'] = dummy_evidence
      entry['evidence']['offline_exit_verified'] = None

    with self.assertRaisesRegex(ValueError, 'ed25519_floor cannot be marked admitted'):
      self._run_with_mutated_packet(mutate)


if __name__ == '__main__':
  unittest.main()
