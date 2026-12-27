import json
import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import dependency_watch as watch


class DependencyWatchTests(unittest.TestCase):
  def test_tracks_nested_locks_and_both_python_inputs(self):
    files = set(watch.lockfiles())
    for pattern in ('**/Cargo.lock', 'library-build-check/locks/*.lock', '**/pnpm-lock.yaml'):
      tracked = subprocess.check_output(['git', 'ls-files', f'experiments/{pattern}'], text=True)
      self.assertTrue(tracked)
      self.assertLessEqual(set(map(Path, tracked.splitlines())), files)
    for name in ('package-lock.json', 'requirements-ci.txt',
                 'experiments/solana-fees/requirements-linux-x86_64.txt'):
      self.assertIn(Path(name), files)

  def test_rejects_unverified_binary(self):
    with TemporaryDirectory() as tmp, patch('subprocess.run'):
      binary = Path(tmp) / 'osv-scanner'
      binary.write_bytes(b'bad download')
      with self.assertRaisesRegex(ValueError, 'checksum'):
        watch.scanner(Path(tmp))

  def test_advisory_exit_is_a_finding_not_a_tool_error(self):
    def fake_scan(args, **kwargs):
      self.assertNotIn('GH_TOKEN', kwargs['env'])
      self.assertEqual(Path(args[-1]).name, 'Cargo.lock')
      data = {'results': [{'source': {'path': args[-1], 'type': 'lockfile'}, 'packages': [{
        'package': {'name': 'failure', 'version': '0.1.8'},
        'groups': [{'ids': ['RUSTSEC-2019-0036'], 'max_severity': '9.8'}],
      }]}]}
      return subprocess.CompletedProcess(args, 1, stdout=json.dumps(data))

    lock = Path('experiments/library-build-check/locks/cggmp24.lock')
    with patch('subprocess.run', side_effect=fake_scan):
      self.assertEqual(watch.scan(Path('scanner'), [lock]),
                       [f'{lock}  failure@0.1.8  9.8  RUSTSEC-2019-0036'])

  def test_missing_result_or_failed_scan_is_not_clean(self):
    for code, error in ((0, ValueError), (127, subprocess.CalledProcessError)):
      result = subprocess.CompletedProcess([], code, stdout='{"results":[]}')
      with patch('subprocess.run', return_value=result), self.assertRaises(error):
        watch.scan(Path('scanner'), [Path('package-lock.json')])

  def test_reads_all_pages_and_reports_even_without_osv_matches(self):
    entry = {'ghsa_id': 'GHSA-4rfx-jcfc-7v4p', 'severity': 'critical',
             'updated_at': '2026-12-03', 'withdrawn_at': None}
    pages = [[dict(entry, withdrawn_at='2026-12-05')], [entry]]
    with patch('subprocess.check_output', return_value=json.dumps(pages)) as command:
      advisories = watch.upstream()
    self.assertEqual(len(advisories), len(watch.SIGNING_REPOS))
    self.assertIn('--paginate', command.call_args.args[0])
    for repo in ('LFDT-Lockness/cggmp21', 'ZcashFoundation/frost'):
      self.assertIn(f'{repo}/security/advisories/GHSA-4rfx-jcfc-7v4p', watch.report([], advisories))

  @patch.dict(os.environ, GITHUB_REPOSITORY='org/repo', GITHUB_RUN_ID='123')
  @patch('subprocess.run')
  @patch.object(watch, 'github_list')
  def test_one_bot_issue_only_changes_on_new_results(self, issues, write):
    issues.return_value = [{'user': {'login': 'other'}, 'body': watch.MARKER}]
    watch.publish(watch.report([], []), False)
    write.assert_not_called()
    content = watch.report(['old'], [])
    watch.publish(content, True)
    self.assertIn('POST', write.call_args.args[0])
    body = json.loads(write.call_args.kwargs['input'])['body']
    issues.return_value.append({'user': {'login': 'github-actions[bot]'}, 'body': body,
                                'number': 7, 'state': 'closed'})
    write.reset_mock()
    watch.publish(content, True)
    write.assert_not_called()
    watch.publish(watch.report(['old', 'new'], []), True)
    self.assertIn('PATCH', write.call_args.args[0])
    self.assertIn('repos/org/repo/issues/7', write.call_args.args[0])
    payload = json.loads(write.call_args.kwargs['input'])
    self.assertEqual(payload['state'], 'open')
    self.assertIn('Added or changed (1, first 10)', payload['body'])
