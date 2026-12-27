import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { collectLintedFiles, findLintExceptionViolations } from './check-lint-exceptions';

const LINE_COMMENT = '//';
const BLOCK_OPEN = '/*';
const BLOCK_CLOSE = '*/';

describe('findLintExceptionViolations', () => {
  const emptyAdrs: readonly string[] = [];
  const acceptedAdrs: readonly string[] = ['ADR-0001'];

  it('rejects oxlint-disable for typescript/no-explicit-any without an ADR', () => {
    const source = `${LINE_COMMENT} oxlint-disable-next-line typescript/no-explicit-any\nconst x: any = 1;\n`;
    const violations = findLintExceptionViolations(source, 'src/example.ts', emptyAdrs);
    expect(violations).toHaveLength(1);
    expect(violations[0]).toContain('-- ADR-NNNN: reason');
  });

  it('rejects multi-line block oxlint-disable listing a guarded rule on a later line', () => {
    const source = [
      `${BLOCK_OPEN} oxlint-disable no-debugger,`,
      ' * typescript/no-explicit-any',
      ` ${BLOCK_CLOSE}`,
      'const x: any = 1;'
    ].join('\n');
    const violations = findLintExceptionViolations(source, 'src/example.ts', emptyAdrs);
    expect(violations).toHaveLength(1);
    expect(violations[0]).toContain('-- ADR-NNNN: reason');
  });

  it('allows multi-line block oxlint-disable with an accepted ADR justification', () => {
    const source = [
      `${BLOCK_OPEN} oxlint-disable no-debugger,`,
      ' * typescript/no-explicit-any -- ADR-0001: generated wasm facade',
      ` ${BLOCK_CLOSE}`
    ].join('\n');
    const violations = findLintExceptionViolations(source, 'src/example.ts', acceptedAdrs);
    expect(violations).toHaveLength(0);
  });

  it('rejects @ts-nocheck and colon-style TypeScript suppressions without an accepted ADR', () => {
    const source = [
      `${LINE_COMMENT} @ts-nocheck`,
      `${LINE_COMMENT} @ts-nocheck: legacy file`,
      `${LINE_COMMENT} @ts-ignore: temporary`,
      `${LINE_COMMENT} @ts-expect-error: test`,
      'export const x = 1;'
    ].join('\n');
    const violations = findLintExceptionViolations(source, 'src/example.ts', emptyAdrs);
    expect(violations).toHaveLength(4);
    expect(violations.every((violation) => violation.includes('-- ADR-NNNN: reason'))).toBe(true);
  });

  it('rejects blanket oxlint-disable without a rule name or ADR', () => {
    const source = `${LINE_COMMENT} oxlint-disable-next-line\nconst x = 1;\n`;
    const violations = findLintExceptionViolations(source, 'src/example.ts', emptyAdrs);
    expect(violations).toHaveLength(1);
  });

  it('rejects guarded suppression referencing an unaccepted ADR', () => {
    const source = `${LINE_COMMENT} oxlint-disable-next-line typescript/no-explicit-any -- ADR-0009: wasm bridge\n`;
    const violations = findLintExceptionViolations(source, 'src/example.ts', acceptedAdrs);
    expect(violations).toHaveLength(1);
    expect(violations[0]).toContain('not an accepted ADR');
  });

  it('allows guarded suppression referencing an accepted ADR with a reason', () => {
    const source = `${LINE_COMMENT} oxlint-disable-next-line typescript/no-explicit-any -- ADR-0001: generated wasm facade\n`;
    const violations = findLintExceptionViolations(source, 'src/example.ts', acceptedAdrs);
    expect(violations).toHaveLength(0);
  });

  it('ignores ordinary comments mentioning effect hook destructuring', () => {
    const hookName = 'useEffect';
    const source = `${LINE_COMMENT} Avoid const { ${hookName} } = React here.\nexport const ok = true;\n`;
    const violations = findLintExceptionViolations(source, 'src/example.ts', emptyAdrs);
    expect(violations).toHaveLength(0);
  });

  it('allows non-guarded rule suppressions', () => {
    const source = `${LINE_COMMENT} oxlint-disable-next-line react/display-name\n`;
    const violations = findLintExceptionViolations(source, 'src/example.ts', emptyAdrs);
    expect(violations).toHaveLength(0);
  });

  it('does not let string literals containing /* hide a guarded suppression before a doc comment', () => {
    const source = [
      "export const glob = 'src/*';",
      `${LINE_COMMENT} oxlint-disable-next-line typescript/no-explicit-any`,
      'export const leaked: any = 1;',
      `${BLOCK_OPEN}* Documentation ${BLOCK_CLOSE}`
    ].join('\n');
    const violations = findLintExceptionViolations(source, 'src/example.ts', emptyAdrs);
    expect(violations).toHaveLength(1);
    expect(violations[0]).toContain('src/example.ts:2');
    expect(violations[0]).toContain('-- ADR-NNNN: reason');
  });

  it('does not let template literals containing /* hide a guarded suppression', () => {
    const source = [
      'export const glob = `src/*`;',
      `${LINE_COMMENT} oxlint-disable-next-line typescript/no-explicit-any`,
      'export const leaked: any = 1;',
      `${BLOCK_OPEN}* Documentation ${BLOCK_CLOSE}`
    ].join('\n');
    const violations = findLintExceptionViolations(source, 'src/example.ts', emptyAdrs);
    expect(violations).toHaveLength(1);
    expect(violations[0]).toContain('src/example.ts:2');
  });

  it('does not let regex literals containing /* hide a guarded suppression', () => {
    const source = [
      'export const separator = /[/*]/;',
      `${LINE_COMMENT} oxlint-disable-next-line typescript/no-explicit-any`,
      'export const leaked: any = 1;',
      `${BLOCK_OPEN}* Documentation ${BLOCK_CLOSE}`
    ].join('\n');
    const violations = findLintExceptionViolations(source, 'src/example.ts', emptyAdrs);
    expect(violations).toHaveLength(1);
    expect(violations[0]).toContain('src/example.ts:2');
    expect(violations[0]).toContain('-- ADR-NNNN: reason');
  });

  it('collects nested folders like tests/ alongside root and src while excluding build outputs', () => {
    const tempRoot = mkdtempSync(join(tmpdir(), 'kukai-lint-exceptions-'));
    try {
      mkdirSync(join(tempRoot, 'tests/e2e'), { recursive: true });
      mkdirSync(join(tempRoot, 'src'), { recursive: true });
      mkdirSync(join(tempRoot, 'node_modules/pkg'), { recursive: true });
      mkdirSync(join(tempRoot, 'dist/assets'), { recursive: true });
      mkdirSync(join(tempRoot, 'coverage'), { recursive: true });

      writeFileSync(join(tempRoot, 'tests/e2e/smoke.ts'), 'export const ok = true;\n');
      writeFileSync(join(tempRoot, 'src/app.tsx'), 'export const app = true;\n');
      writeFileSync(join(tempRoot, 'src/app.module.d.css.ts'), 'export {};\n');
      writeFileSync(join(tempRoot, 'node_modules/pkg/index.ts'), 'export {};\n');
      writeFileSync(join(tempRoot, 'dist/assets/index.js'), 'export {};\n');
      writeFileSync(join(tempRoot, 'coverage/report.js'), 'export {};\n');

      const files = collectLintedFiles(tempRoot);
      expect(files).toContain('tests/e2e/smoke.ts');
      expect(files).toContain('src/app.tsx');
      expect(files.some((file) => file.startsWith('node_modules/'))).toBe(false);
      expect(files.some((file) => file.startsWith('dist/'))).toBe(false);
      expect(files.some((file) => file.startsWith('coverage/'))).toBe(false);
      expect(files.some((file) => file.endsWith('.d.css.ts'))).toBe(false);
    } finally {
      rmSync(tempRoot, { recursive: true, force: true });
    }
  });

  it('collects top-level apps/web/*.ts files alongside src/**/*.{ts,tsx} while excluding .d.css.ts', () => {
    const files = collectLintedFiles(import.meta.dirname);
    expect(files).toContain('vite.config.ts');
    expect(files).toContain('oxlint.config.ts');
    expect(files).toContain('check-lint-exceptions.ts');
    expect(files).toContain('src/main.tsx');
    expect(files.some((file) => file.endsWith('.d.css.ts'))).toBe(false);
  });
});
