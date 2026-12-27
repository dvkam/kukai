"""Read-only lockfile and upstream advisory scan; publish only from trusted CI."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

SCANNER = 'https://github.com/google/osv-scanner/releases/download/v2.8.1/osv-scanner_linux_amd64'
SHA256 = '57f5f728d1d2e5fe74c38e9e900d3ce707316b206360cfc3a798eb997d183b1f'
LOCKS = (':(glob)**/package-lock.json', ':(glob)**/pnpm-lock.yaml', ':(glob)**/Cargo.lock',
         'experiments/library-build-check/locks/*.lock', ':(glob)**/requirements*.txt')
SIGNING_REPOS = (
  'LFDT-Lockness/cggmp21', 'ZcashFoundation/frost', 'supranational/blst',
  'RustCrypto/elliptic-curves', 'dalek-cryptography/curve25519-dalek', 'poanetwork/threshold_crypto',
  'RustCrypto/signatures', 'LFDT-Lockness/generic-ec', 'LFDT-Lockness/fast-paillier',
)
MARKER = '<!-- kukai-dependency-watch -->'


def scanner(directory: Path) -> Path:
  binary = directory / 'osv-scanner'
  subprocess.run(['curl', '-fsSL', '--retry', '3', '-o', binary, SCANNER], check=True)
  if hashlib.sha256(binary.read_bytes()).hexdigest() != SHA256:
    raise ValueError('OSV-Scanner checksum mismatch')
  binary.chmod(0o700)
  return binary


def lockfiles() -> list[Path]:
  names = subprocess.check_output(['git', 'ls-files', '-z', '--', *LOCKS], text=True)
  return [Path(name) for name in names.split('\0') if name]


def scan(binary: Path, files: list[Path]) -> list[str]:
  args = [str(binary), 'scan', 'source', '--format', 'json', '--all-packages', '--all-vulns']
  sources = {}
  with TemporaryDirectory() as tmp:
    for index, source in enumerate(files):
      # OSV infers the parser from the basename, including for retained Cargo locks.
      name = 'Cargo.lock' if source.suffix == '.lock' else source.name
      copy = Path(tmp) / str(index) / name
      copy.parent.mkdir()
      shutil.copyfile(source, copy)
      sources[str(copy)] = source
      args.extend(['-L', str(copy)])
    if not sources:
      raise ValueError('No dependency files found')
    env = os.environ.copy()
    env.pop('GH_TOKEN', None)
    result = subprocess.run(args, cwd=tmp, env=env, capture_output=True, text=True, check=False)
    print(result.stderr, end='', file=sys.stderr)
    if result.returncode not in (0, 1):  # 1 means vulnerabilities, not a scanner failure.
      result.check_returncode()
    # A failed step, such as resolving indirect packages, also exits with 1 if there are findings.
    if 'Error running' in result.stderr:
      raise ValueError('Incomplete OSV report; a scanner step failed, see its output above')

  checked = set()
  findings = set()
  for entry in json.loads(result.stdout)['results']:
    source = sources[entry['source']['path']]
    if entry['packages']:
      checked.add(source)
    print(f"{source}: {len(entry['packages'])} packages ({entry['source']['type']})")
    for item in entry['packages']:
      package = item['package']
      for group in item.get('groups', []):
        ids = ', '.join(sorted(group['ids']))
        score = group.get('max_severity') or 'unscored'
        findings.add(f"{source}  {package['name']}@{package['version']}  {score}  {ids}")
  missing = set(files) - checked
  if missing or (result.returncode == 1 and not findings):
    raise ValueError(f'Incomplete OSV report; missing inputs: {missing}')
  # The wallet's own files come first, so that a shortened report keeps them.
  return sorted(findings, key=lambda line: ('/' in line.split('  ', 1)[0], line))


def github_list(path: str) -> list[dict]:
  pages = subprocess.check_output(['gh', 'api', '--paginate', '--slurp', path], text=True)
  return [record for page in json.loads(pages) for record in page]


def upstream() -> list[str]:
  advisories = []
  for repo in SIGNING_REPOS:
    entries = github_list(f'repos/{repo}/security-advisories?state=published&per_page=100')
    print(f'{repo}: {len(entries)} published advisories')
    for entry in entries:
      if not entry['withdrawn_at']:
        url = f"https://github.com/{repo}/security/advisories/{entry['ghsa_id']}"
        advisories.append(f"- {entry['severity']} {url} (updated {entry['updated_at']})")
  return sorted(advisories)


def report(findings: list[str], advisories: list[str]) -> str:
  return '\n'.join([
    '### Upstream signing advisories',
    'All published, non-withdrawn notices, **not** necessarily applicable to our versions.',
    '', *advisories, '',
    f'### OSV: {len(findings)} matches (including development dependencies)',
    'File, package@version, maximum score, advisory IDs. Check reachability before acting.',
    '', *[f'    {line}' for line in findings],
  ])


def report_lines(text: str) -> list[str]:
  return [line for line in text.splitlines() if line.startswith(('- ', '    '))]


def render(lines: list[str]) -> str:
  # Indented lines after a list belong to the list. Without the fence, `@angular/core` would be a mention.
  notices = [line for line in lines if line.startswith('- ')]
  findings = [line for line in lines if not line.startswith('- ')]
  return '\n'.join([*notices, *(['', '```text', *findings, '```'] if findings else [])])


def changes(title: str, lines: list[str]) -> str:
  return f'### {title} ({len(lines)}, first 10)\n\n{render(lines[:10])}\n\n' if lines else ''


def shorten(text: str) -> str:
  return text if len(text) <= 64000 else text[:64000].rsplit('\n', 1)[0] + '\n\nTruncated; see complete results above.'


def write_issue(method: str, endpoint: str, payload: dict[str, str]) -> None:
  subprocess.run(['gh', 'api', '--method', method, endpoint, '--input', '-', '--jq', '.html_url'],
                 input=json.dumps(payload), text=True, check=True)


def publish(content: str, has_findings: bool) -> None:
  endpoint = f"repos/{os.environ['GITHUB_REPOSITORY']}/issues"
  issues = github_list(f'{endpoint}?creator=github-actions%5Bbot%5D&state=all&per_page=100')
  existing = next((issue for issue in issues if 'pull_request' not in issue
                   and issue['user']['login'] == 'github-actions[bot]'
                   and (issue['body'] or '').startswith(MARKER)), None)
  fingerprint = f"{MARKER}\n<!-- {hashlib.sha256(content.encode()).hexdigest()} -->"
  if existing and existing['body'].startswith(fingerprint):
    return
  if not existing and not has_findings:
    return

  run = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
  body = f'{fingerprint}\n[Scan and complete results]({run}) · R-13 (#123). Keep triage in comments.\n\n'
  added = []
  if existing:
    # The body starts with the changes of the previous run. Compare with its full report only.
    old = report_lines('### Upstream' + existing['body'].partition('### Upstream')[2])
    new = report_lines(content)
    added = [line for line in new if line not in old]
    body += changes('Added or changed', added)
    body += changes('Removed or changed', [line for line in old if line not in new])
  body = shorten(body + content)
  if not existing:
    title = 'Dependency watch: review lockfile and signing-library advisories'
    write_issue('POST', endpoint, {'title': title, 'body': body})
    return

  endpoint += f"/{existing['number']}"
  if added:
    # GitHub sends no notification for an edited body. Comment first: if the edit below fails,
    # the next run repeats the notice instead of losing it. Name every line: the next run knows them all.
    notice = f'[Complete results]({run})\n\n### Added or changed ({len(added)})\n\n{render(added)}'
    write_issue('POST', f'{endpoint}/comments', {'body': shorten(notice)})
  is_open = has_findings and (bool(added) or existing['state'] == 'open')
  write_issue('PATCH', endpoint, {'body': body, 'state': 'open' if is_open else 'closed'})


def main() -> None:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--publish', action='store_true', help='Update the GitHub Actions tracking issue')
  args = parser.parse_args()
  with TemporaryDirectory() as tmp:
    binary = scanner(Path(tmp))
    findings = scan(binary, lockfiles())
  advisories = upstream()
  content = report(findings, advisories)
  print(content)
  if summary := os.environ.get('GITHUB_STEP_SUMMARY'):
    with open(summary, 'a') as output:
      print(content, file=output)
  if args.publish:
    publish(content, bool(findings or advisories))


if __name__ == '__main__':
  main()
