# Dependency watch (R-13)

[Issue #123](https://github.com/dvkam/kukai/issues/123) complements Dependabot alerts. This detects published advisories, not malicious releases, and does not clear the [supply-chain risk](owners.md). No automatic upgrades.

## Operation

[Dependency watch](../../.github/workflows/dependency-watch.yml) runs Mondays at 06:27 UTC, manually, and read-only on PRs touching its inputs, implementation or tests. Findings appear in the Actions summary; they do not fail the build. Download, checksum, API, extraction and incomplete-report errors, including a failed lookup of indirect packages, fail the watch instead of publishing an all-clear. Existing frozen installs, offline checks and required CI jobs do not depend on these services.

Only scheduled or manual runs on `production` get issue writes. The first nonempty report opens one tracking issue. Later runs compare the results and update that bot issue only on change, with the first ten added and removed lines. All added or changed lines are also posted as a comment, because GitHub sends no notification for an edited issue text. Texts over 64,000 characters are shortened. Lines cut from the issue count as added again on the next change, so a notice may repeat. If the comment is shortened too, its count and the linked results are the only sign of the lines cut from it. The full report is in the run summary. Record triage in comments, not the generated body. A closed issue reopens only when a line is added or changed. If results only disappear, it stays closed. A fully empty report closes it. The upstream list includes history, so do not expect zero notices even after patching.

1. After merging, run **Actions → Dependency watch → Run workflow** on `production`. Verify the summary and issue; repeat to check deduplication. Schedules only run from the default branch.
2. For new IDs check the affected range, actual callers, target and build vs runtime. Look up OSV IDs at `https://osv.dev/vulnerability/<ID>`. Prioritize signing, stored keys and attacker-controlled inputs. Link remediation or a scoped non-reachability argument in the issue.
3. When adding a signing library, add its source repository to `SIGNING_REPOS` in the [watch script](../../scripts/dependency_watch.py). Keep workflow paths and lock discovery aligned when adding package formats. Verify the release asset digest and rerun the smoke check when bumping the scanner.

## Reproduce

Linux x86-64, Python 3.12, Git, curl and authenticated GitHub CLI with `--slurp`. Run from the checkout root. No application dependencies are installed or executed. The script verifies OSV-Scanner 2.8.1 against a pinned SHA-256 and scans temporary copies. Package/version metadata goes to external advisory and resolution services. Inputs are pinned; live advisories and Python transitive resolution are not.

```sh
python3 scripts/dependency_watch.py
python3 -m unittest discover -s tests -p test_dependency_watch.py
# Live positive control, without adding a vulnerable dependency to the repository:
python3 - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from scripts.dependency_watch import scan, scanner
with TemporaryDirectory() as tmp:
  path = Path(tmp) / 'requirements.txt'
  path.write_text('requests==2.19.1\n')
  hits = scan(scanner(path.parent), [path])
  assert any('requests@2.19.1' in line and 'PYSEC-2018-28' in line for line in hits), hits
PY
```

## First local run, 27 December 2026

On `630ea3c3` plus the watch, the positive control reported PYSEC-2018-28. OSV returned **423 file/package/version/advisory-group matches**, not 423 unique vulnerabilities:

| Input | Matches | Notes |
| --- | ---: | --- |
| Root npm lock | 306 | Includes development tools; not equivalent to npm's affected-package count. |
| React pnpm lock | 6 | Both YAML documents, 256 packages. `pnpm --dir experiments/react-toolchain audit --json` (12.23.0) also reported six: cross-spawn, glob and minimatch. |
| Seven Cargo.lock files and two retained build locks | 111 | Includes unscored RustSec notices. For example, failure 0.1.8 comes through threshold_crypto in the tz4 test, not a selected production dependency. |
| CI and Solana requirements | 0 | Three pins each. OSV also resolved four indirect CI packages. The CI list is not a full transitive lock; this does not audit the runner image. |

GitHub's repository security-advisory endpoints returned ten non-withdrawn notices across six upstreams, regardless of version or subproject. They include [both cggmp24 notices](capabilities/README.md#security-and-audit-boundaries) missing from the scan results; 0.7.0 fixes both. The [FROST notice](https://github.com/ZcashFoundation/frost/security/advisories/GHSA-wgq8-vr6r-mqxm) concerns frost-core 2.x before 2.2.0, not 3.0.0. Review new upstream notices even when OSV finds no matches.

## Inherited wallet: all 43 runtime reports

`npm audit --omit=dev --json` with npm 10.8.3 reproduced [the issue](https://github.com/dvkam/kukai/issues/123): 1 critical, 14 high, 18 moderate, 10 low. The lock is identical to `153ea2bd`. npm 11.20.0 with `--package-lock-only` listed 42, omitting the socket.io-client parent. These are package-level decisions, including parents flagged through children; they are not claims of exploitability or completed fixes. Update means refresh via the owning dependency and retest, not force an audit fix.

| Package | Severity | Decision | Reason or next check |
| --- | --- | --- | --- |
| `@angular/animations` | moderate | Update | Keep aligned with patched core. |
| `@angular/common` | high | Update | HTTP XSRF and formatting paths need review even without SSR. |
| `@angular/compiler` | high | Update | Template sanitization; retest bound attributes. |
| `@angular/core` | high | Update | Move off 17 as a set; check XSS and dynamic bindings. |
| `@angular/forms` | moderate | Update | Inherits common/core/browser findings. |
| `@angular/platform-browser` | moderate | Update | Browser rendering depends on affected core/common. |
| `@angular/platform-browser-dynamic` | moderate | Update | Align compiler and browser platform. |
| `@angular/router` | high | Update | SSR-specific paths do not apply to this SPA; core/common still flagged. |
| `@babel/core` | low | Update | Source map file reads affect tooling; handle untrusted inputs. |
| `@babel/runtime` | moderate | Update | Refresh nested regex helpers via broadcast-channel. |
| `@ecadlabs/beacon-dapp` | low | Update | Inherits the WalletConnect transport chain. |
| `@ecadlabs/beacon-sdk` | low | Update | Move the pinned fork with its transports; retest permissions. |
| `@ecadlabs/beacon-transport-walletconnect` | low | Update | Pull in updated sign-client and utils. |
| `@ethersproject/signing-key` | low | Replace | Move parent off elliptic-backed signing. |
| `@ethersproject/transactions` | low | Update | Select a transaction stack without that signing-key path. |
| `@sentry/angular-ivy` | high | Replace | Migrate to compatible Angular integration; no npm fix indicated. |
| `@stablelib/ed25519` | moderate | Update | Verification malleability; retest signature rejection. |
| `@taquito/michelson-encoder` | moderate | Update | Domains client pulls older rpc/utils. |
| `@taquito/rpc` | moderate | Update | Refresh nested utils with Domains dependencies. |
| `@taquito/tzip16` | moderate | Update | Refresh nested encoder, rpc and utils. |
| `@taquito/utils` | moderate | Update | Check both stablelib and elliptic paths. |
| `@tezos-domains/manager` | moderate | Update | Pull in refreshed Michelson and RPC dependencies. |
| `@tezos-domains/taquito` | moderate | Update | Upgrade via taquito-client; retest name resolution. |
| `@walletconnect/core` | low | Update | Inherits utils findings. |
| `@walletconnect/sign-client` | low | Update | Upgrade with core/utils; retest session requests. |
| `@walletconnect/utils` | low | Update | Require removal of elliptic and old transactions chain. |
| `ajv` | moderate | Update | Check use of dynamic data validation options. |
| `bn.js` | moderate | Update | Nested under elliptic; remove old copy or patch loop risk. |
| `broadcast-channel` | moderate | Update | Major refresh for Babel runtime; retest tab coordination. |
| `browserslist` | high | Update | Build queries and custom stats can consume resources. |
| `cross-spawn` | critical | Not reachable in browser | No Windows process spawning in a web page. Update for Windows tooling. |
| `defu` | high | Update | Prototype pollution when merging untrusted defaults. |
| `elliptic` | low | Replace | Operation service directly uses secp256k1; preserve compatibility tests. |
| `engine.io-client` | high | Update | Inherits ws; align transport versions. |
| `h3` | high | Update | Server handlers, not SPA routes; patch for tool/server consumers. |
| `moment` | moderate | Update | Check locale selection inputs and patched parent availability. |
| `node-forge` | high | Update | Prioritize 1.4.1 or later; see stored-key check below. |
| `pbkdf2` | moderate | Update | Legacy wallet decryption uses it; retest long-password handling. |
| `picomatch` | high | Update | Refresh nested glob matchers; avoid untrusted patterns. |
| `semver` | moderate | Update | Refresh root and Babel copies for range parsing. |
| `socket.io-client` | high | Update | Pull in patched parser; check override. |
| `socket.io-parser` | high | Update | Review pinned 4.2.4 override; bound binary attachment handling. |
| `ws` | high | Update | Refresh both Node copies for resource exhaustion. |

[EncryptionService](../../src/app/services/encryption/encryption.service.ts) uses Forge AES-GCM for v2/v3 and does **not** set the [affected tagLength option](https://github.com/advisories/GHSA-5cwg-6vw7-rj6p). Do not infer that every notice is about certificates or that every indirect caller is safe. Retest existing encrypted wallets and rejected tags when upgrading. No dependency or application code changes are part of this watch.
