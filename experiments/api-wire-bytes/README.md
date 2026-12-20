# API wire-byte experiments

This directory contains a reproducible endpoint-level measurement of Kukai's TzKT traffic.

## What is measured

`measure_tzkt.py` sends the current and candidate TzKT queries for four public mainnet account shapes and records the response body exactly as received with `Accept-Encoding: gzip`.

The metric is **compressed response-body bytes**. It is a useful API proxy metric, but it is not total network wire bytes: it excludes request and response headers, HTTP/2 HPACK, TLS/TCP/framing, retransmissions, static assets, media, WebSockets, DNS and browser cache behavior. Measurements are live snapshots and drift as accounts and indexer state change.

## Run

```bash
python3 experiments/api-wire-bytes/measure_tzkt.py --output experiments/api-wire-bytes/tzkt-latest.json
```

No Python dependencies outside the standard library are required. The script only performs read-only TzKT GET requests.

## 2026-12-20 snapshot

The checked-in `tzkt-baseline-2026-12-20.json` compares the inherited unprojected queries with the candidate `select.values` queries implemented in `TzktService`.

| Account shape | Steady refresh current | Steady refresh candidate | Reduction | Changed refresh current | Changed refresh candidate | Reduction |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| empty | 107 B | 107 B | 0.00% | 131 B | 131 B | 0.00% |
| small (31 tokens) | 21,395 B | 1,464 B | 93.16% | 42,443 B | 7,236 B | 82.95% |
| medium (401 tokens) | 140,340 B | 3,588 B | 97.44% | 150,970 B | 6,204 B | 95.89% |
| large (2,024 tokens) | 980,361 B | 15,260 B | 98.44% | 992,923 B | 19,704 B | 98.02% |

A steady refresh is the account detail request plus the nonzero token-balance request that runs on every poll. A changed refresh additionally includes native operations, token transfers and transaction hash/block lookup. The custom `/accounts/{address}/operations` endpoint does not support `select.values`, so it is intentionally unchanged in the candidate group.

## Correctness constraints found during review

- `/accounts?address=...` does not return TzKT's synthetic `empty` account object, while `/accounts/{address}` does. The small possible saving from projecting account rows is therefore not worth changing account semantics in the first optimization.
- `select.values` returns positional arrays, not nested objects. The TypeScript implementation must map them explicitly and test ordering, duplicates, malformed rows and large integer strings.
- Removing embedded token metadata requires a replacement metadata lookup. Kukai fetches `/tokens?contract=...&tokenId=...&select.values=contract.address,tokenId,standard,metadata` only when `getTokenMetadata` has no usable cached metadata.
- Counter-based skipping is not a safe first optimization. Equality of account/indexer counters across an interval is not a collision-proof token-balance state version, and zero-balance removal/reorg behavior needs a dedicated correctness design.
- A delta query using `lastLevel.gt` must not keep `balance.ne=0`; otherwise balances transferred down to zero are omitted and remain stale locally.

## Next measurement layer

Before claiming a release-level total-wire-byte reduction, add a Chromium/CDP or proxy harness that measures complete cold, warm, idle and media flows, including headers, cache hits, static assets and WebSockets. Endpoint-level evidence is appropriate for this PR because the measured JSON body reduction is large and the parser behavior is directly regression-tested.
