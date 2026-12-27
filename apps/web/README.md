# Kukai React web app (`apps/web`)

Provisional read-only web application for milestone [M4a](../../docs/program/poc-scope.md#finish-line-and-order-of-work) ([issue #92](https://github.com/dvkam/kukai/issues/92), decision [POC-003](../../docs/program/react-web-layout.md)).

- **Provisional status:** Layout and navigation remain provisional until G1 concept selection ([issue #9](https://github.com/dvkam/kukai/issues/9), [issue #11](https://github.com/dvkam/kukai/issues/11)).
- **Scope boundary:** Read-only public address history and transaction detail using synthetic data only. No sign-in, no signing, no keys, and no live RPC/indexer provider.
- **Coexistence:** Lives in `apps/web/` with its own `package.json`, `pnpm-workspace.yaml`, and `pnpm-lock.yaml`, isolated from the inherited Angular wallet at repository root.

## Commands

Run from `apps/web` with Node 26.13.x and pnpm 12.23.0:

```sh
pnpm install --frozen-lockfile
pnpm dedupe --check
pnpm run lint
pnpm run format:check
pnpm run typecheck
pnpm test
pnpm run build
pnpm run build:profile
```

For local development, run `pnpm dev`. After editing any `.module.css` file, run `pnpm run styles:types` and commit the updated `.module.d.css.ts` declaration.

## Supply-chain and profiling notes

- `pnpm-workspace.yaml` enforces `autoDedupe`, `dedupePeers`, `strictPeerDependencies`, `minimumReleaseAge: 1440` with `minimumReleaseAgeStrict`, `trustPolicy: no-downgrade` (with a pinned single-package exclusion for `tsrs@7.1.0-beta.tsrs5`, matching PR #91), `blockExoticSubdeps`, `strictDepBuilds` with `allowBuilds: {}`, `engineStrict`, and `lockfile.includeResolutionSettings`.
- `pnpm run build:profile` runs `vite build --mode profile` with `react-dom/profiling`, enabling React `Profiler` measurements in both `window.__PERF__` and `performance.getEntriesByName('Read-only journey render')`. Regular production builds omit the profiler wrapper and `window.__PERF__`.
