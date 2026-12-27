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

  def _copy_required_lockfiles(self, tmp_root: Path, manifest: dict) -> None:
    lock_paths = {
        lock_rel for lock_rel, _, _ in g3.LOCKFILE_ADVISORY_CHECKS
    } | {
        entry['lockfile']
        for entry in manifest['key_types'].values()
        if entry.get('lockfile') is not None
    }
    for rel in lock_paths:
      dst = tmp_root / rel
      dst.parent.mkdir(parents=True, exist_ok=True)
      shutil.copyfile(ROOT / rel, dst)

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
    for rel in (
        'experiments/ed25519-signing/exit/evidence/run.json',
        'experiments/secp256k1-signing/exit/evidence/namespace-2026-12-25.json',
        'experiments/secp256k1-signing/exit/evidence/threshold-namespace-run.json',
        'experiments/secp256k1-signing/exit/evidence/tz2-local-namespace.json',
    ):
      with self.subTest(rel=rel):
        def mutate(manifest: dict, target: str = rel) -> None:
          del manifest['artifacts'][target]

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
      manifest['phase4_custody_tickets_unblocked'] = True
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

  def test_fabricated_g3_pass_reusing_cargo_lock_fails(self) -> None:
    fake_ev = 'experiments/secp256k1-signing/Cargo.lock'

    def mutate_manifest(manifest: dict) -> None:
      manifest['verdict'] = 'pass'
      manifest['owner_signoff'] = 'accepted'
      manifest['owner_signoff_evidence'] = fake_ev
      manifest['phase4_custody_tickets_unblocked'] = True
      manifest['default_tezos_account_status'] = 'decided'
      for gate in ('G1', 'G2', 'C2', 'C3'):
        manifest['prerequisite_gates'][gate] = {'status': 'passed', 'evidence': fake_ev}
      for dec in manifest['architecture_decisions'].values():
        dec['status'] = 'decided'
        dec['evidence'] = fake_ev
      for floor_key in ('ed25519_floor', 'secp256k1_floor'):
        entry = manifest['key_types'][floor_key]
        entry['production_gate_status'] = 'admitted'
        entry['open_blockers'] = []
        entry['critical_advisories'] = []
        entry['independent_review_booked'] = True
        entry['iphone_measured'] = True
        entry['evidence']['independent_review_booked'] = fake_ev
        entry['evidence']['iphone_measured'] = fake_ev

    def mutate_readme(readme: str) -> str:
      return readme.replace('`BLOCKED`', '`PASS`').replace('| **Blocked**:', '| **Admitted**:', 2)

    with self.assertRaisesRegex(ValueError, 'structured JSON evidence record'):
      self._run_with_mutated_packet(mutate_manifest, mutate_readme)

  def test_closed_decision_contradicting_owners_md_fails(self) -> None:
    with tempfile.TemporaryDirectory() as tmp:
      tmp_root = Path(tmp)
      owners_dst = tmp_root / 'docs/program/owners.md'
      owners_dst.parent.mkdir(parents=True, exist_ok=True)
      shutil.copyfile(ROOT / 'docs/program/owners.md', owners_dst)

      manifest = self._load_manifest()
      for rel in (
          'experiments/ed25519-signing/Cargo.lock',
          'experiments/ed25519-signing/browser/evidence/latency-2026-11-25.json',
          'experiments/ed25519-signing/exit/evidence/run.json',
          'experiments/secp256k1-signing/Cargo.lock',
          'experiments/secp256k1-signing/browser/evidence/latency-2026-12-25.json',
          'experiments/secp256k1-signing/exit/evidence/namespace-2026-12-25.json',
          'experiments/secp256k1-signing/exit/evidence/tz2-local-namespace.json',
      ):
        dst = tmp_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, dst)

      q27_rel = 'docs/program/g3-review/q27-decision.json'
      q27_path = tmp_root / q27_rel
      q27_path.parent.mkdir(parents=True, exist_ok=True)
      q27_payload = json.dumps({
          'record_type': 'architecture_decision',
          'question': 'Q-27',
          'status': 'decided',
          'owner': 'dvkam',
          'decision': 'tz1',
      })
      q27_path.write_text(q27_payload, encoding='utf-8')
      manifest['artifacts'][q27_rel] = hashlib.sha256(q27_payload.encode('utf-8')).hexdigest()
      manifest['architecture_decisions']['Q-27']['status'] = 'decided'
      manifest['architecture_decisions']['Q-27']['evidence'] = q27_rel

      readme_text = (ROOT / 'docs/program/g3-review/README.md').read_text(encoding='utf-8')
      with self.assertRaisesRegex(ValueError, 'still \'Open\' in docs/program/owners.md'):
        g3.check_gate_invariants(tmp_root, manifest, readme_text)

  def test_mixed_case_admitted_status_rejected(self) -> None:
    def mutate_manifest(manifest: dict) -> None:
      manifest['key_types']['tezos_tz4']['production_gate_status'] = 'Admitted'

    def mutate_readme(readme: str) -> str:
      return readme.replace(
          '**In scope by owner decision, not admitted**; no library without a dealer selected yet | **Blocked**:',
          '**In scope by owner decision, not admitted**; no library without a dealer selected yet | **Admitted**:',
          1,
      )

    with self.assertRaisesRegex(ValueError, "Invalid production_gate_status 'Admitted'"):
      self._run_with_mutated_packet(mutate_manifest, mutate_readme)

  def test_made_up_library_version_fails_against_cargo_lock(self) -> None:
    def mutate_version(manifest: dict) -> None:
      manifest['key_types']['secp256k1_floor']['pinned_version'] = '9.9.9'
      manifest['key_types']['secp256k1_floor']['pinned_implementation'] = 'cggmp24 9.9.9'

    with self.assertRaisesRegex(ValueError, 'does not match'):
      self._run_with_mutated_packet(mutate_version)

  def test_nulling_expected_pinned_crate_or_version_fails(self) -> None:
    for key_name in ('secp256k1_floor', 'tezos_tz2', 'tezos_tz3', 'ed25519_floor'):
      with self.subTest(key_name=key_name):
        def mutate(manifest: dict, k: str = key_name) -> None:
          manifest['key_types'][k]['pinned_crate'] = None
          manifest['key_types'][k]['pinned_version'] = None

        with self.assertRaisesRegex(ValueError, 'must pin expected crate'):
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

        if lock_rel == 'experiments/secp256k1-signing/Cargo.lock':
          for k in ('secp256k1_floor', 'tezos_tz2'):
            manifest['key_types'][k]['pinned_version'] = '0.7.0-alpha.3'
            manifest['key_types'][k]['pinned_implementation'] = 'cggmp24 0.7.0-alpha.3'
            manifest['key_types'][k]['critical_advisories'] = []

        readme_text = (ROOT / 'docs/program/g3-review/README.md').read_text(encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'must list critical advisories'):
          g3.check_lockfile_versions_and_advisories(tmp_root, manifest, readme_text)

  def test_stale_or_unrelated_exit_citations_rejected(self) -> None:
    alpha_exit = 'experiments/secp256k1-signing/exit/evidence/run.json'
    alpha_sha = hashlib.sha256((ROOT / alpha_exit).read_bytes()).hexdigest()
    cases = [
        (
            'secp256k1_alpha_exit',
            'secp256k1_floor',
            alpha_exit,
            alpha_sha,
            'does not establish current secp256k1 offline exit',
        ),
        (
            'tz2_alpha_evm_exit',
            'tezos_tz2',
            alpha_exit,
            alpha_sha,
            'does not establish tz2 offline exit',
        ),
        (
            'tz3_verify_md_instructions',
            'tezos_tz3',
            'experiments/p256-signing/verify.md',
            None,
            'structured JSON evidence record',
        ),
        (
            'tz4_candidate_screen_run',
            'tezos_tz4',
            'experiments/tz4-screen/evidence/run.json',
            None,
            'does not establish private-namespace offline exit',
        ),
    ]
    for label, key_name, ev_path, extra_sha, err_pat in cases:
      with self.subTest(label=label):
        def mutate(
            manifest: dict,
            k: str = key_name,
            p: str = ev_path,
            s: str | None = extra_sha,
        ) -> None:
          if s is not None:
            manifest['artifacts'][p] = s
          manifest['key_types'][k]['offline_exit_verified'] = True
          manifest['key_types'][k]['evidence']['offline_exit_verified'] = p

        with self.assertRaisesRegex(ValueError, err_pat):
          self._run_with_mutated_packet(mutate)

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
      with self.subTest(label=label), self.assertRaisesRegex(
          ValueError, 'requires an evidence file path|still \'Open\' in docs/program/owners.md'
      ):
        self._run_with_mutated_packet(mutator)

  def test_default_tezos_status_decided_without_q27_evidence_fails(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['default_tezos_account_status'] = 'decided'

    with self.assertRaisesRegex(ValueError, 'requires closed Q-27 evidence'):
      self._run_with_mutated_packet(mutate)

  def test_blocked_tz4_and_deferred_tezos_types_cannot_be_default(self) -> None:
    for tz_type in ('tz2', 'tz3', 'tz4', 'tz5'):
      with self.subTest(tz_type=tz_type):
        def mutate(manifest: dict, t: str = tz_type) -> None:
          manifest['default_tezos_account_recommendation'] = t

        with self.assertRaisesRegex(ValueError, 'cannot select a deferred or unadmitted/unselected'):
          self._run_with_mutated_packet(mutate)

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
            '**In scope by owner decision, not admitted**; no library without a dealer selected yet | **Blocked**:',
            '**In scope by owner decision, not admitted**; no library without a dealer selected yet | **Admitted**:',
            'G3 status for tezos_tz4 out of sync',
        ),
        (
            'secp256k1_l2_verified',
            '| **Unavailable** (no production refresh; compromise requires L3 migration) |',
            '| **Verified** (production refresh ready) |',
            'L2 refresh for secp256k1_floor out of sync',
        ),
        (
            'floor_tier_changed_to_optional',
            '| **secp256k1** (Ethereum, Base) | **Floor** |',
            '| **secp256k1** (Ethereum, Base) | Optional |',
            'tier cell for secp256k1_floor out of sync',
        ),
        (
            'chain_replaced_ethereum_with_solana',
            '| **secp256k1** (Ethereum, Base) | **Floor** |',
            '| **secp256k1** (Solana, Base) | **Floor** |',
            'key/chains cell for secp256k1_floor out of sync',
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
        ('(**26** verified, **19/19** mutations caught)', '(**26** verified, **18/18** mutations caught)'),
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

  def test_q28_cannot_recommend_deferral_and_tz4_unselected_pin_checked(self) -> None:
    def mutate_q28(manifest: dict) -> None:
      manifest['architecture_decisions']['Q-28']['recommendation'] = 'Defer owned tz4 accounts'

    with self.assertRaisesRegex(ValueError, 'Q-28 recommendation must reflect tz4 in scope'):
      self._run_with_mutated_packet(mutate_q28)

    def mutate_readme_tz4_pin(readme: str) -> str:
      old = 'None selected (`blst 0.3.17` trusted-dealer reference only; [tz4 lock](../../../experiments/tz4-screen/Cargo.lock))'
      self.assertIn(old, readme)
      return readme.replace(old, '`blst 9.9.9`', 1)

    with self.assertRaisesRegex(ValueError, 'unselected implementation cell for tezos_tz4 out of sync'):
      self._run_with_mutated_packet(readme_mutator=mutate_readme_tz4_pin)

  def test_pinned_implementation_rejects_prerelease_suffix_on_stable_pin(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['key_types']['secp256k1_floor']['pinned_implementation'] = 'cggmp24 0.7.0-alpha.3'

    with self.assertRaisesRegex(ValueError, 'must match exact version token'):
      self._run_with_mutated_packet(mutate)

  def test_evm_exit_not_verified_string_rejected(self) -> None:
    with tempfile.TemporaryDirectory() as tmp:
      tmp_root = Path(tmp)
      manifest = self._load_manifest()
      for rel in (
          'docs/program/owners.md',
          'experiments/ed25519-signing/Cargo.lock',
          'experiments/ed25519-signing/browser/evidence/latency-2026-11-25.json',
          'experiments/ed25519-signing/exit/evidence/run.json',
          'experiments/secp256k1-signing/Cargo.lock',
          'experiments/secp256k1-signing/browser/evidence/latency-2026-12-25.json',
          'experiments/secp256k1-signing/exit/evidence/tz2-local-namespace.json',
      ):
        dst = tmp_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, dst)

      exit_rel = 'experiments/secp256k1-signing/exit/evidence/namespace-2026-12-25.json'
      exit_data = json.loads((ROOT / exit_rel).read_text(encoding='utf-8'))
      exit_data['cases']['chain_1'] = 'not verified'
      exit_data['cases']['chain_8453'] = 'not verified'
      exit_text = json.dumps(exit_data)
      exit_dst = tmp_root / exit_rel
      exit_dst.parent.mkdir(parents=True, exist_ok=True)
      exit_dst.write_text(exit_text, encoding='utf-8')
      manifest['artifacts'][exit_rel] = hashlib.sha256(exit_text.encode('utf-8')).hexdigest()

      readme_text = (ROOT / 'docs/program/g3-review/README.md').read_text(encoding='utf-8')
      with self.assertRaisesRegex(ValueError, 'does not establish current secp256k1 offline exit'):
        g3.check_gate_invariants(tmp_root, manifest, readme_text)

  def test_substituting_dec24_browser_run_fails_empirical_counts(self) -> None:
    dec24 = 'experiments/secp256k1-signing/browser/evidence/latency-2026-12-24.json'
    dec24_sha = hashlib.sha256((ROOT / dec24).read_bytes()).hexdigest()

    def mutate(manifest: dict) -> None:
      manifest['artifacts'][dec24] = dec24_sha
      manifest['key_types']['secp256k1_floor']['evidence']['browser_wasm_measured'] = dec24

    with self.assertRaisesRegex(ValueError, 'secp256k1_browser_setup_total_ms'):
      self._run_with_mutated_packet(mutate)

  def test_premature_pass_verdict_rejected(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['verdict'] = 'pass'

    with self.assertRaisesRegex(ValueError, 'G3 verdict "pass" requires|cannot be "pass"'):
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
          manifest['key_types'][k]['l2_refresh_status'] = 'verified'

        with self.assertRaisesRegex(ValueError, 'l2_refresh_status="unavailable"'):
          self._run_with_mutated_packet(mutate)

  def test_g5_audit_requirement_cannot_be_dropped(self) -> None:
    def mutate(manifest: dict) -> None:
      manifest['g5_audit_required'] = False

    with self.assertRaisesRegex(ValueError, 'g5_audit_required=true'):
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
    with tempfile.TemporaryDirectory() as tmp:
      tmp_root = Path(tmp)
      manifest = self._load_manifest()
      for rel in (
          'docs/program/owners.md',
          'experiments/ed25519-signing/Cargo.lock',
          'experiments/ed25519-signing/browser/evidence/latency-2026-11-25.json',
          'experiments/secp256k1-signing/Cargo.lock',
          'experiments/secp256k1-signing/browser/evidence/latency-2026-12-25.json',
          'experiments/secp256k1-signing/exit/evidence/namespace-2026-12-25.json',
          'experiments/secp256k1-signing/exit/evidence/tz2-local-namespace.json',
      ):
        dst = tmp_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, dst)

      iphone_rel = 'docs/program/g3-review/ed25519-iphone.json'
      review_rel = 'docs/program/g3-review/ed25519-review.json'
      for rel, payload in (
          (
              iphone_rel,
              {
                  'record_type': 'iphone_measurement',
                  'subject': 'ed25519_floor',
                  'passed': True,
                  'device_model': 'iPhone 15',
                  'pinned_version': '3.0.0',
              },
          ),
          (
              review_rel,
              {
                  'record_type': 'independent_review_booking',
                  'subject': 'ed25519_floor',
                  'status': 'booked',
                  'reviewer': 'External Crypto Lab',
                  'pinned_version': '3.0.0',
              },
          ),
      ):
        p = tmp_root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(payload)
        p.write_text(text, encoding='utf-8')
        manifest['artifacts'][rel] = hashlib.sha256(text.encode('utf-8')).hexdigest()

      entry = manifest['key_types']['ed25519_floor']
      entry['production_gate_status'] = 'admitted'
      entry['open_blockers'] = []
      entry['critical_advisories'] = []
      entry['independent_review_booked'] = True
      entry['iphone_measured'] = True
      entry['browser_wasm_measured'] = True
      entry['offline_exit_verified'] = False
      entry['evidence']['independent_review_booked'] = review_rel
      entry['evidence']['iphone_measured'] = iphone_rel
      entry['evidence']['offline_exit_verified'] = None

      readme_text = (ROOT / 'docs/program/g3-review/README.md').read_text(encoding='utf-8')
      with self.assertRaisesRegex(ValueError, 'ed25519_floor cannot be marked admitted'):
        g3.check_gate_invariants(tmp_root, manifest, readme_text)


if __name__ == '__main__':
  unittest.main()
