import { existsSync, globSync, readFileSync } from 'node:fs';
import { basename, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const GUARDED_RULES = [
  'no-explicit-any',
  'no-restricted-imports',
  'no-restricted-properties'
] as const;

const IGNORED_DIRS = new Set(['node_modules', 'dist', 'dist-profile', 'coverage', '.git']);

const DISABLE_DIRECTIVE_PATTERN =
  /^(?:oxlint|eslint)-disable(?:-next-line|-line)?(?:\s+([\s\S]*))?$/;
const TS_SUPPRESSION_PATTERN = /^@ts-(?:ignore|expect-error)(?:\s+([\s\S]*))?$/;
const EFFECT_DESTRUCTURE_PATTERN =
  /\b(?:const|let|var)\s*\{[^}]*\b(?:useEffect|useLayoutEffect|useInsertionEffect)\b[^}]*\}\s*=/g;
const ADR_REASON_PATTERN = /^ADR-(\d{4}):\s+\S/;
const ACCEPTED_STATUS_PATTERN = /^\s*(?:\*\*)?status(?:\*\*)?:\s*accepted\b/im;

interface ExtractedComment {
  readonly line: number;
  readonly text: string;
}

function extractComments(content: string): readonly ExtractedComment[] {
  const comments: ExtractedComment[] = [];
  const templateBraceDepths: number[] = [];
  let line = 1;
  let i = 0;

  const advanceTemplateChunk = (): void => {
    while (i < content.length) {
      const ch = content[i];
      if (ch === '\\') {
        if (content[i + 1] === '\n') {
          line += 1;
        }
        i += 2;
        continue;
      }
      if (ch === '`') {
        i += 1;
        return;
      }
      if (ch === '$' && content[i + 1] === '{') {
        templateBraceDepths.push(0);
        i += 2;
        return;
      }
      if (ch === '\n') {
        line += 1;
      }
      i += 1;
    }
  };

  while (i < content.length) {
    const ch = content[i];
    const next = content[i + 1];

    if (ch === '\n') {
      line += 1;
      i += 1;
      continue;
    }

    if (ch === "'" || ch === '"') {
      const quote = ch;
      i += 1;
      while (i < content.length) {
        const inner = content[i];
        if (inner === '\\') {
          if (content[i + 1] === '\n') {
            line += 1;
          }
          i += 2;
          continue;
        }
        if (inner === quote) {
          i += 1;
          break;
        }
        if (inner === '\n') {
          line += 1;
          i += 1;
          break;
        }
        i += 1;
      }
      continue;
    }

    if (ch === '`') {
      i += 1;
      advanceTemplateChunk();
      continue;
    }

    if (templateBraceDepths.length > 0) {
      const topIndex = templateBraceDepths.length - 1;
      if (ch === '{') {
        templateBraceDepths[topIndex] = (templateBraceDepths[topIndex] ?? 0) + 1;
        i += 1;
        continue;
      }
      if (ch === '}') {
        const depth = templateBraceDepths[topIndex] ?? 0;
        if (depth === 0) {
          templateBraceDepths.pop();
          i += 1;
          advanceTemplateChunk();
          continue;
        }
        templateBraceDepths[topIndex] = depth - 1;
        i += 1;
        continue;
      }
    }

    if (ch === '/' && next === '/') {
      const startLine = line;
      i += 2;
      const start = i;
      while (i < content.length && content[i] !== '\n') {
        i += 1;
      }
      comments.push({ line: startLine, text: content.slice(start, i) });
      continue;
    }

    if (ch === '/' && next === '*') {
      const startLine = line;
      i += 2;
      const start = i;
      while (i < content.length && !(content[i] === '*' && content[i + 1] === '/')) {
        if (content[i] === '\n') {
          line += 1;
        }
        i += 1;
      }
      comments.push({ line: startLine, text: content.slice(start, i) });
      if (i < content.length) {
        i += 2;
      }
      continue;
    }

    i += 1;
  }

  return comments;
}

function lineNumberAt(content: string, index: number): number {
  let line = 1;
  for (let i = 0; i < index; i += 1) {
    if (content[i] === '\n') {
      line += 1;
    }
  }
  return line;
}

function normalizeCommentBody(raw: string): string {
  return raw
    .split('\n')
    .map((line) => line.replace(/^\s*\*\s?/, '').trim())
    .join(' ')
    .trim();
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

export function collectLintedFiles(cwd: string): readonly string[] {
  const matched = globSync('**/*.{ts,tsx,mts,cts,js,jsx,mjs,cjs}', {
    cwd,
    exclude: ['node_modules/**', 'dist/**', 'dist-profile/**', 'coverage/**', '.git/**']
  });
  return [...new Set(matched)]
    .filter((file) => {
      if (file.endsWith('.d.css.ts')) {
        return false;
      }
      const parts = file.split(/[\\/]/);
      return !parts.some((part) => IGNORED_DIRS.has(part));
    })
    .toSorted();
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

  for (const comment of extractComments(content)) {
    const normalized = normalizeCommentBody(comment.text);

    const disableMatch = DISABLE_DIRECTIVE_PATTERN.exec(normalized);
    if (disableMatch !== null) {
      const body = disableMatch[1] ?? '';
      const separatorIndex = body.indexOf('--');
      const ruleList = separatorIndex === -1 ? body : body.slice(0, separatorIndex);
      const reasonPart = separatorIndex === -1 ? '' : body.slice(separatorIndex + 2);

      if (isGuardedRuleList(ruleList)) {
        const error = validateAdrJustification(
          reasonPart,
          acceptedAdrs,
          filePath,
          comment.line,
          'Guarded lint suppression'
        );
        if (error !== null) {
          violations.push(error);
        }
      }
      continue;
    }

    const tsMatch = TS_SUPPRESSION_PATTERN.exec(normalized);
    if (tsMatch !== null) {
      const body = tsMatch[1] ?? '';
      const separatorIndex = body.indexOf('--');
      const reasonPart = separatorIndex === -1 ? '' : body.slice(separatorIndex + 2);
      const error = validateAdrJustification(
        reasonPart,
        acceptedAdrs,
        filePath,
        comment.line,
        'TypeScript suppression'
      );
      if (error !== null) {
        violations.push(error);
      }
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
  const webRoot = import.meta.dirname;
  const repoRoot = resolve(webRoot, '../..');
  const acceptedAdrs = loadAcceptedAdrs(repoRoot);
  const files = collectLintedFiles(webRoot);

  let hasErrors = false;
  for (const file of files) {
    const content = readFileSync(resolve(webRoot, file), 'utf8');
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
