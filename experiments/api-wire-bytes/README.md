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
| small (35 tokens) | 23,629 B | 1,575 B | 93.33% | 43,820 B | 6,671 B | 84.78% |
| medium (401 tokens) | 140,340 B | 3,620 B | 97.42% | 150,970 B | 6,236 B | 95.87% |
| large (2,024 tokens) | 980,361 B | 15,762 B | 98.39% | 992,923 B | 20,206 B | 97.96% |

A steady refresh is the account detail request plus the nonzero token-balance request that runs on every poll. A changed refresh additionally includes native operations, token transfers and transaction hash/block lookup. The custom `/accounts/{address}/operations` endpoint does not support `select.values`, so it is intentionally unchanged in the candidate group.

## Correctness constraints found during review

- `/accounts?address=...` does not return TzKT's synthetic `empty` account object, while `/accounts/{address}` does. The small possible saving from projecting account rows is therefore not worth changing account semantics in the first optimization.
- `select.values` returns positional arrays, not nested objects. The TypeScript implementation must map them explicitly and test ordering, duplicates, malformed rows and large integer strings.
- Removing embedded token metadata requires a replacement metadata lookup. Kukai fetches `/tokens?contract=...&tokenId=...&select.values=contract.address,tokenId,standard,metadata` only when `getTokenMetadata` has no usable cached metadata.
- The balance projection still includes `token.standard` because otherwise FA1.2 tokens can be misclassified as FA2 when metadata comes from Taquito. A live spot check measured the cost at +32 compressed bytes for the 401-token account and +502 compressed bytes for the 2,024-token account.
- Cold first discovery is a deliberate trade-off not captured by the warm-refresh snapshot: a wallet with N previously unknown tokens can queue N individual targeted metadata lookups through Kukai's two metadata workers. Batched metadata retrieval or conditional cold-import projection should be evaluated before claiming cold-import total-byte improvement.
- Counter-based skipping is not a safe first optimization. Equality of account/indexer counters across an interval is not a collision-proof token-balance state version, and zero-balance removal/reorg behavior needs a dedicated correctness design.
- A delta query using `lastLevel.gt` must not keep `balance.ne=0`; otherwise balances transferred down to zero are omitted and remain stale locally.

## Tezos Domains lookup snapshot

`measure_lookup.py` sends the inherited and candidate Tezos Domains reverse-record queries and records exact JSON request-body bytes plus compressed response-body bytes. Run it with:

```bash
python3 experiments/api-wire-bytes/measure_lookup.py --output experiments/api-wire-bytes/lookup-wire-bytes.json
```

The 2026-12-24 snapshot in `lookup-wire-bytes.json` measured ten live domain-owning addresses. For a one-hour five-minute polling session, candidate wallet refresh TTL/in-flight dedupe reduced modeled body traffic by 91.73% for one address and 91.98% for ten addresses (12 legacy polls to 1 candidate poll). A batch of ten activity rows for the same counterparty was reduced by 56.90% after request-address deduplication and removing the unused domain `id` field. Two overlapping logical lookups for one address were reduced by 50.35% because the legacy `pendingLookups` increment evaluated to `NaN` and never deduplicated the second request. A separate 15-address probe returned 13 named rows with `first: 50`; without pagination the live API returned only its default first ten rows.

These are endpoint body measurements and deterministic client-side request-count models, not complete transport wire bytes: headers, TLS/TCP framing, cache behavior and unrelated application traffic are excluded.

## Next measurement layer

Before claiming a release-level total-wire-byte reduction, add a Chromium/CDP or proxy harness that measures complete cold, warm, idle and media flows, including headers, cache hits, static assets and WebSockets. Endpoint-level evidence is appropriate for this PR because the measured JSON body reduction is large and the parser behavior is directly regression-tested.
