import json
import os
import subprocess
import unittest
from itertools import pairwise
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
      return subprocess.CompletedProcess(args, 1, stdout=json.dumps(data), stderr='')

    lock = Path('experiments/library-build-check/locks/cggmp24.lock')
    with patch('subprocess.run', side_effect=fake_scan):
      self.assertEqual(watch.scan(Path('scanner'), [lock]),
                       [f'{lock}  failure@0.1.8  9.8  RUSTSEC-2019-0036'])

  def test_missing_result_or_failed_scan_is_not_clean(self):
    for code, error in ((0, ValueError), (127, subprocess.CalledProcessError)):
      result = subprocess.CompletedProcess([], code, stdout='{"results":[]}', stderr='')
      with patch('subprocess.run', return_value=result), self.assertRaises(error):
        watch.scan(Path('scanner'), [Path('package-lock.json')])

  def test_failed_indirect_lookup_is_not_clean_when_there_are_findings(self):
    # OSV-Scanner 2.8.1 without deps.dev: the error is on stderr, the findings win the exit code.
    def fake_scan(args, **kwargs):
      data = {'results': [{'source': {'path': args[-1], 'type': 'lockfile'}, 'packages': [{
        'package': {'name': 'a', 'version': '1'}, 'groups': [{'ids': ['X-1']}]}]}]}
      error = 'Error running transitivedependency/requirements enricher: failed resolution'
      return subprocess.CompletedProcess(args, 1, stdout=json.dumps(data), stderr=error)

    with patch('subprocess.run', side_effect=fake_scan), self.assertRaisesRegex(ValueError, 'step failed'):
      watch.scan(Path('scanner'), [Path('requirements-ci.txt')])

  def test_own_lock_file_comes_first(self):
    def fake_scan(args, **kwargs):
      paths = [value for flag, value in pairwise(args) if flag == '-L']
      item = {'package': {'name': 'a', 'version': '1'}, 'groups': [{'ids': ['X-1']}]}
      data = {'results': [{'source': {'path': path, 'type': 'lockfile'}, 'packages': [item]} for path in paths]}
      return subprocess.CompletedProcess(args, 1, stdout=json.dumps(data), stderr='')

    files = [Path('experiments/react-toolchain/pnpm-lock.yaml'), Path('package-lock.json')]
    with patch('subprocess.run', side_effect=fake_scan):
      self.assertTrue(watch.scan(Path('scanner'), files)[0].startswith('package-lock.json'))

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

  def run_publish(self, before, after, state, has_findings=True):
    """Publish `after` on top of an issue that shows `before`; return the writes as (method, path, payload)."""
    with (patch.dict(os.environ, GITHUB_REPOSITORY='org/repo', GITHUB_RUN_ID='123'),
          patch('subprocess.run') as write, patch.object(watch, 'github_list', return_value=[]) as issues):
      watch.publish(before, True)
      body = json.loads(write.call_args.kwargs['input'])['body']
      issues.return_value = [{'user': {'login': 'github-actions[bot]'}, 'body': body, 'number': 42, 'state': state}]
      write.reset_mock()
      watch.publish(after, has_findings)
      self.assertIn('state=all', issues.call_args.args[0])  # Otherwise a closed issue gets a duplicate.
      for call in write.call_args_list:
        self.assertTrue(call.kwargs['check'])
      return [(call.args[0][3], call.args[0][4], json.loads(call.kwargs['input'])) for call in write.call_args_list]

  def test_new_result_is_a_comment_before_the_edit(self):
    for state in ('open', 'closed'):
      comment, edit = self.run_publish(watch.report(['old'], []), watch.report(['old', 'new'], []), state)
      self.assertEqual(comment[:2], ('POST', 'repos/org/repo/issues/42/comments'))
      self.assertIn('    new', comment[2]['body'])
      self.assertNotIn('    old', comment[2]['body'])
      self.assertEqual((edit[0], edit[2]['state']), ('PATCH', 'open'))

  def test_comment_names_every_new_line_and_the_issue_only_ten(self):
    new = [f'new{number:02}' for number in range(12)]
    advisory = '- critical https://example.org/GHSA-new'
    comment, edit = self.run_publish(watch.report(['old'], []), watch.report(['old', *new], [advisory]), 'open')
    for line in (advisory, *(f'    {name}' for name in new)):
      self.assertIn(line, comment[2]['body'].splitlines())
    self.assertIn(f'{advisory}\n\n```text\n    new00\n', comment[2]['body'])  # Findings aren't part of the list.
    self.assertTrue(comment[2]['body'].endswith('    new11\n```'))
    self.assertIn('/actions/runs/123', comment[2]['body'])
    summary = edit[2]['body'].partition('### Upstream')[0]
    self.assertIn(advisory, summary)
    self.assertIn('new08', summary)
    self.assertNotIn('new09', summary)

  def test_long_texts_fit_and_say_that_they_are_shortened(self):
    long = [f'{number:05} {"x" * 80}' for number in range(1000)]
    for write in self.run_publish(watch.report(['old'], []), watch.report(['old', *long], []), 'open'):
      self.assertLess(len(write[2]['body']), 65536)
      self.assertTrue(write[2]['body'].endswith('Truncated; see complete results above.'))

  def test_removed_result_is_listed_without_comment_or_reopening(self):
    for state in ('open', 'closed'):
      writes = self.run_publish(watch.report(['old', 'gone'], []), watch.report(['old'], []), state)
      self.assertEqual([write[0] for write in writes], ['PATCH'])
      self.assertEqual(writes[0][2]['state'], state)
      self.assertIn('### Removed or changed (1, first 10)\n\n\n```text\n    gone\n```', writes[0][2]['body'])

  def test_empty_report_closes_the_issue(self):
    writes = self.run_publish(watch.report(['old'], []), watch.report([], []), 'open', has_findings=False)
    self.assertEqual([(write[0], write[2]['state']) for write in writes], [('PATCH', 'closed')])

  def test_result_that_returns_is_new_again(self):
    # The body of the second run still names 'gone' under "Removed"; that must not hide its return.
    with (patch.dict(os.environ, GITHUB_REPOSITORY='org/repo', GITHUB_RUN_ID='123'),
          patch('subprocess.run') as write, patch.object(watch, 'github_list', return_value=[]) as issues):
      for lines in (['old', 'gone'], ['old'], ['old', 'gone']):
        write.reset_mock()
        watch.publish(watch.report(lines, []), True)
        body = json.loads(write.call_args.kwargs['input'])['body']
        issues.return_value = [{'user': {'login': 'github-actions[bot]'}, 'body': body, 'number': 7, 'state': 'open'}]
    self.assertEqual([call.args[0][3] for call in write.call_args_list], ['POST', 'PATCH'])

  def test_main_publishes_only_when_asked(self):
    for argv, times in (([], 0), (['--publish'], 1)):
      with (patch('sys.argv', ['dependency_watch.py', *argv]), patch.dict(os.environ, GITHUB_STEP_SUMMARY=''),
            patch.object(watch, 'scanner'), patch.object(watch, 'scan', return_value=[]),
            patch.object(watch, 'upstream', return_value=['- notice']), patch.object(watch, 'publish') as publish):
        watch.main()
      self.assertEqual(publish.call_count, times)
      if times:
        self.assertTrue(publish.call_args.args[1])  # An upstream notice alone counts as a finding.
