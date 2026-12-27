import { existsSync, globSync, readFileSync } from 'node:fs';
import { basename, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const GUARDED_RULES = [
  'no-explicit-any',
  'no-restricted-imports',
  'no-restricted-properties'
] as const;

const DISABLE_DIRECTIVE_PATTERN =
  /(?:\/\/|\/\*)\s*(?:oxlint|eslint)-disable(?:-next-line|-line)?\b([^\n*]*)/g;
const TS_SUPPRESSION_PATTERN = /(?:\/\/|\/\*)\s*@ts-(?:ignore|expect-error)\b([^\n*]*)/g;
const EFFECT_DESTRUCTURE_PATTERN =
  /\b(?:const|let|var)\s*\{[^}]*\b(?:useEffect|useLayoutEffect|useInsertionEffect)\b[^}]*\}\s*=/g;
const ADR_REASON_PATTERN = /^ADR-(\d{4}):\s+\S/;
const ACCEPTED_STATUS_PATTERN = /^\s*(?:\*\*)?status(?:\*\*)?:\s*accepted\b/im;

function lineNumberAt(content: string, index: number): number {
  let line = 1;
  for (let i = 0; i < index; i += 1) {
    if (content[i] === '\n') {
      line += 1;
    }
  }
  return line;
}

function isGuardedRuleList(ruleList: string): boolean {
  const normalized = ruleList.trim();
  if (normalized.length === 0) {
    return true;
  }
  return GUARDED_RULES.some((rule) => normalized.includes(rule));
}

function validateAdrJustification(
  reasonPart: string,
  acceptedAdrs: readonly string[],
  filePath: string,
  line: number,
  directiveKind: string
): string | null {
  const trimmed = reasonPart.trim();
  const match = ADR_REASON_PATTERN.exec(trimmed);
  if (match === null) {
    return `${filePath}:${String(line)} ${directiveKind} requires "-- ADR-NNNN: reason" pointing at an accepted ADR`;
  }
  const adrId = `ADR-${match[1] ?? ''}`;
  if (!acceptedAdrs.includes(adrId)) {
    return `${filePath}:${String(line)} ${directiveKind} references ${adrId}, which is not an accepted ADR`;
  }
  return null;
}

export function loadAcceptedAdrs(repoRoot: string): readonly string[] {
  const accepted: string[] = [];
  const adrDirs = [resolve(repoRoot, 'docs/program/adr'), resolve(repoRoot, 'docs/adr')];

  for (const dir of adrDirs) {
    if (!existsSync(dir)) {
      continue;
    }
    for (const file of globSync('ADR-*.md', { cwd: dir })) {
      const idMatch = /^(ADR-\d{4})\b/.exec(basename(file));
      if (idMatch?.[1] === undefined) {
        continue;
      }
      const text = readFileSync(resolve(dir, file), 'utf8');
      if (ACCEPTED_STATUS_PATTERN.test(text) && !accepted.includes(idMatch[1])) {
        accepted.push(idMatch[1]);
      }
    }
  }

  return accepted;
}

export function findLintExceptionViolations(
  content: string,
  filePath: string,
  acceptedAdrs: readonly string[]
): readonly string[] {
  const violations: string[] = [];

  for (const match of content.matchAll(DISABLE_DIRECTIVE_PATTERN)) {
    const body = match[1] ?? '';
    const separatorIndex = body.indexOf('--');
    const ruleList = separatorIndex === -1 ? body : body.slice(0, separatorIndex);
    const reasonPart = separatorIndex === -1 ? '' : body.slice(separatorIndex + 2);

    if (isGuardedRuleList(ruleList)) {
      const line = lineNumberAt(content, match.index);
      const error = validateAdrJustification(
        reasonPart,
        acceptedAdrs,
        filePath,
        line,
        'Guarded lint suppression'
      );
      if (error !== null) {
        violations.push(error);
      }
    }
  }

  for (const match of content.matchAll(TS_SUPPRESSION_PATTERN)) {
    const body = match[1] ?? '';
    const separatorIndex = body.indexOf('--');
    const reasonPart = separatorIndex === -1 ? '' : body.slice(separatorIndex + 2);
    const line = lineNumberAt(content, match.index);
    const error = validateAdrJustification(
      reasonPart,
      acceptedAdrs,
      filePath,
      line,
      'TypeScript suppression'
    );
    if (error !== null) {
      violations.push(error);
    }
  }

  for (const match of content.matchAll(EFFECT_DESTRUCTURE_PATTERN)) {
    const line = lineNumberAt(content, match.index);
    violations.push(
      `${filePath}:${String(line)} Destructuring React effect hooks is disallowed in apps/web without an accepted ADR`
    );
  }

  return violations;
}

function runCli(): void {
  const repoRoot = resolve(import.meta.dirname, '../..');
  const acceptedAdrs = loadAcceptedAdrs(repoRoot);
  const files = globSync('src/**/*.{ts,tsx}').filter((file) => !file.endsWith('.d.css.ts'));

  let hasErrors = false;
  for (const file of files) {
    const content = readFileSync(file, 'utf8');
    const violations = findLintExceptionViolations(content, file, acceptedAdrs);
    for (const violation of violations) {
      console.error(violation);
      hasErrors = true;
    }
  }

  if (hasErrors) {
    process.exitCode = 1;
  }
}

const entryArg = process.argv[1];
if (entryArg !== undefined && import.meta.url === pathToFileURL(entryArg).href) {
  runCli();
}
