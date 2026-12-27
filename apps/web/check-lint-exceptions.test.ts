import { describe, expect, it } from 'vitest';
import { findLintExceptionViolations } from './check-lint-exceptions';

describe('findLintExceptionViolations', () => {
  const emptyAdrs: readonly string[] = [];
  const acceptedAdrs: readonly string[] = ['ADR-0001'];

  it('rejects oxlint-disable for typescript/no-explicit-any without an ADR', () => {
    const source = '// oxlint-disable-next-line typescript/no-explicit-any\nconst x: any = 1;\n';
    const violations = findLintExceptionViolations(source, 'src/example.ts', emptyAdrs);
    expect(violations).toHaveLength(1);
    expect(violations[0]).toContain('-- ADR-NNNN: reason');
  });

  it('rejects blanket oxlint-disable without a rule name or ADR', () => {
    const source = '// oxlint-disable-next-line\nconst x = 1;\n';
    const violations = findLintExceptionViolations(source, 'src/example.ts', emptyAdrs);
    expect(violations).toHaveLength(1);
  });

  it('rejects guarded suppression referencing an unaccepted ADR', () => {
    const source =
      '// oxlint-disable-next-line typescript/no-explicit-any -- ADR-0009: wasm bridge\n';
    const violations = findLintExceptionViolations(source, 'src/example.ts', acceptedAdrs);
    expect(violations).toHaveLength(1);
    expect(violations[0]).toContain('not an accepted ADR');
  });

  it('allows guarded suppression referencing an accepted ADR with a reason', () => {
    const source =
      '// oxlint-disable-next-line typescript/no-explicit-any -- ADR-0001: generated wasm facade\n';
    const violations = findLintExceptionViolations(source, 'src/example.ts', acceptedAdrs);
    expect(violations).toHaveLength(0);
  });

  it('rejects destructuring React effect hooks', () => {
    const source = 'const { useEffect } = React;\n';
    const violations = findLintExceptionViolations(source, 'src/example.ts', emptyAdrs);
    expect(violations).toHaveLength(1);
    expect(violations[0]).toContain('Destructuring React effect hooks');
  });

  it('allows non-guarded rule suppressions', () => {
    const source = '// oxlint-disable-next-line react/display-name\n';
    const violations = findLintExceptionViolations(source, 'src/example.ts', emptyAdrs);
    expect(violations).toHaveLength(0);
  });
});
