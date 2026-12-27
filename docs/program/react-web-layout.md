# React web app layout and first read-only journey

Execution decision POC-003. Accountable owner: `dvkam`. Accepted: 27 December 2026. Execution ticket: [issue #92](https://github.com/dvkam/kukai/issues/92). Program milestone: [M4a](poc-scope.md#finish-line-and-order-of-work).

This decision records the accepted `apps/web` directory layout, package boundaries, coexistence with the inherited Angular wallet, and the provisional first read-only journey. It builds on [POC-001 and POC-002](poc-scope.md), [DEC-014 and Appendix W](program-plan-v0.5.1.md#appendix-w-web-foundation-carried-from-plan-v2), and the verified toolchain fixture in [PR #91](https://github.com/dvkam/kukai/pull/91). Screens and navigation remain provisional until G1 ([issue #11](https://github.com/dvkam/kukai/issues/11)), and this decision passes no production gate (G0 through G5).

## Repository layout and coexistence

```text
apps/web/
  index.html
  package.json                 Isolated pnpm 12 manifest (Node 26, React 19, Vite 8, TS 7)
  pnpm-workspace.yaml          pnpm 12 supply-chain and dedupe settings
  pnpm-lock.yaml               Frozen lockfile checked in CI
  tsconfig.json                Strict ES2025 TypeScript 7.0.2 config
  vite.config.ts               Native React Compiler + profiling build mode
  oxlint.config.ts             Rust tsrs type-aware rules, native React, jsx-a11y, vitest
  oxfmt.config.ts              Pinned Oxfmt config
  check-css-declarations.ts    Rejects orphan .d.css.ts files
  check-lint-exceptions.ts     Enforces accepted ADR justification on guarded suppressions
  src/
    main.tsx                   StrictMode + profiling-mode Profiler entry
    styles/
      tokens.css               Shared design tokens as CSS custom properties
      base.css                 Base reset, typography, focus-visible defaults
    domain/
      address.ts               Public address format validation and read-only types
      syntheticData.ts         Deterministic synthetic addresses and transactions
    features/
      read-only-journey/       Provisional address history and transaction detail UI
    platform/
      telemetry.ts             Typed reportEvent/reportError interface with no-op sink
```

### Coexistence with the inherited Angular wallet

- The inherited Angular application remains at repository root (`src/`, `angular.json`, `package.json`, `package-lock.json`) and continues to run on Node 24.22.1 under the `wallet` CI job for security and loss-of-funds fixes only ([POC-002](poc-scope.md#the-inherited-angular-wallet)).
- `apps/web` uses its own `package.json`, `pnpm-workspace.yaml`, and `pnpm-lock.yaml` without Nx or Bazel. Root ESLint and Prettier do not manage `apps/web`; Oxlint and Oxfmt gate `apps/web` directly.
- Once the inherited wallet is retired, its SCSS, Karma/Jasmine, Angular ESLint, and install-time Webpack patch (`patch.js`) are removed. Python verification checks remain while program experiments use them.

### Shared package and custody boundaries

- `apps/web` currently has no workspace package dependencies outside its own manifest.
- Future shared TypeScript packages belong under `packages/*` and are added only when a second consumer or an explicit boundary requires them.
- Per [POC-002](poc-scope.md#finish-line-and-order-of-work), all code touching keys, signing, or recovery stays under `experiments/` until G3 passes. `apps/web` must not import from `experiments/`.
- After G3 passes, the Rust WASM core will live in `packages/core-wasm/` behind a hand-written typed facade (`packages/core-wasm/generated/` excluded from lint per Appendix W and future ADR-0001).

## First read-only journey (provisional until G1)

**Journey:** Open one public address and inspect its transaction history and one transaction in detail, using synthetic data only.

- **Provisional layout and navigation:** All navigation chrome and screen layout in `apps/web` are explicitly provisional until the three product concepts are compared in [issue #9](https://github.com/dvkam/kukai/issues/9) and one is selected at the G1 review ([issue #11](https://github.com/dvkam/kukai/issues/11)).
- **Scope boundary:** No sign-in, no signing, no key storage, and no live RPC or indexer provider.
- **Required states:** Ready (transaction list and selectable transaction detail), loading, empty (valid address with no transactions), offline (with retry), error (with retry), and inline address validation.
- **Done criteria:**
  1. Operates with keyboard-only navigation and at 320 px viewport width with no horizontal overflow.
  2. Exercises loading, empty, offline, and error states alongside the ready history and transaction-detail flow.
  3. Passes every CI check from PR #91 on every pull request and push to `production` or `main`.

## Pinned toolchain, styling, and profiling

- **Toolchain pins:** Node 26.13.1 in CI (`>=26.13.0 <27.0.0`), pnpm 12.23.0, React 19.3.1, Vite 8.3.8 with `@vitejs/plugin-react` 6.3.0 and `oxc-transform-react` 0.156.0 (native React Compiler), TypeScript 7.0.2, Oxlint 1.95.0 with Rust `tsrs` (`7.1.0-beta.tsrs5`), Oxfmt 0.80.0, Vitest 5.1.1 with `happy-dom` 21.0.4 for DOM interaction tests, and `typed-css-modules` 0.9.1.
- **Guarded rules:** Oxlint enables all 62 type-aware rules, native React and React Compiler rules, `jsx-a11y`, `vitest`, `typescript/no-explicit-any`, restricts `useEffect`, `useLayoutEffect`, and `useInsertionEffect` both as imports (`no-restricted-imports`) and member calls (`no-restricted-properties`), and blocks imports from `experiments/`; `check-lint-exceptions.ts` enforces `-- ADR-NNNN: reason` pointing at an accepted ADR on any suppression of a guarded rule (per Appendix W).
- **Styling and browsers:** CSS Modules for component styles with shared design tokens imported as CSS custom properties (`src/styles/tokens.css`). CI verifies CSS declaration freshness (`check-css-declarations.ts`, `tcm --listDifferent`, `tsc --noEmit`). TypeScript 7.1 Content Mappers will be revisited after stable release with editor, bundler, and lint parity. Browser target is Baseline 2025 (Chrome and Edge 140, Firefox 140 ESR, Safari and iOS 18.4) with no global polyfills.
- **Profiling:** `pnpm run build:profile` runs `vite build --mode profile` with `react-dom/profiling` and wraps the app in React `Profiler`, recording render durations in both `window.__PERF__` and `performance.measure`. Regular production builds omit the profiler wrapper and `window.__PERF__`. Pair profiling runs with uninstrumented browser journey measurements at p50, p90, p95, and p99 when latency measurements run.

## Rejected alternatives and remaining assumptions

- **Rejected: Portfolio / asset-first first screen.** A portfolio landing screen would prematurely choose the "asset-first" product concept before G1 (#9, #11). An address history and transaction-detail viewer is required by all three concepts and needs no login or keys.
- **Rejected: Sharing the root npm manifest with Angular 17.** Sharing dependencies would break Node 26 / TypeScript 7 isolation and pnpm 12 supply-chain controls (`minimumReleaseAge`, `strictDepBuilds`, `trustPolicy`).
- **Rejected: Adding Nx or Bazel.** Explicitly ruled out in Section 7 and Appendix C of the baseline plan.
- **Rejected: Live data providers or signing code in `apps/web`.** Disallowed before service boundaries (G2) and key/custody admission (G3) under POC-002.
- **Remaining assumptions and reviewer outcomes:** `dvkam` is the accountable owner and reviewer for this PoC decision. Layout and navigation remain provisional until G1 (#11). Performance budgets remain unset until G1. Independent security, protocol, and legal reviews remain unfilled and deferred per [POC-001](poc-scope.md).
