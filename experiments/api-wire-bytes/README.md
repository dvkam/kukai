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

## TzKT delta-sync snapshot (2026-12-24)

`measure_tzkt_delta.py` compares three steady-state polling implementations:

1. inherited unprojected account plus full balances;
2. the PR #95 account detail plus projected full balances;
3. projected account fields plus cached token-balance state, with token-balance requests skipped while the account's `tokenTransfersCount` is unchanged and a full resync every 20 polls.

Run it with:

```bash
python3 experiments/api-wire-bytes/measure_tzkt_delta.py --output experiments/api-wire-bytes/tzkt-delta-latest.json
```

Compressed response-body bytes, amortized over 20 unchanged polls:

| Account shape | Inherited | PR #95 | Delta candidate | vs PR #95 | vs inherited |
| --- | ---: | ---: | ---: | ---: | ---: |
| empty | 107 B | 107 B | 2 B | 98.13% | 98.13% |
| small | 30,924 B | 1,789 B | 136.7 B | 92.36% | 99.56% |
| medium | 134,968 B | 3,390 B | 219.2 B | 93.53% | 99.84% |
| large | 987,073 B | 15,968 B | 853.5 B | 94.65% | 99.91% |

The same script reports a second metric, `estimated_http1_body_and_header_bytes`, because `kukai.api.tzkt.io` uses HTTP/1.1 and per-request headers dominate a 2 B empty delta response. That metric reconstructs the Python harness's HTTP/1.1 request/response headers; browser headers differ, so it is an envelope rather than exact browser wire bytes. On that basis the steady-state candidate reduction versus PR #95 is 47.51% for the empty edge case and 71.19–90.75% for token-holding accounts; reduction versus the inherited implementation is 97.27–99.84% for token-holding accounts.

Changed-poll measurements use a live 5,000-block delta window and are workload-dependent. In the 2026-12-24 snapshot those windows contained 2, 30 and 3 rows for small, medium and large; compressed-body reduction versus PR #95 was 21.09%, 51.23% and 75.35% after including unchanged activity endpoints. Cold first sync still requires one full balance scan, so the large-account cold improvement versus PR #95 was only 3.15%; the optimization is aimed at repeated polling.

## Correctness constraints found during review

- `/accounts?address=...` does not return TzKT's synthetic `empty` account object, while `/accounts/{address}` does. The delta implementation explicitly treats an absent projected row as an unindexed account and selects only the account fields already consumed for state hashing.
- `select.values` returns positional arrays, not nested objects. The TypeScript implementation must map them explicitly and test ordering, duplicates, malformed rows and large integer strings.
- Removing embedded token metadata requires a replacement metadata lookup. Kukai fetches `/tokens?contract=...&tokenId=...&select.values=contract.address,tokenId,standard,metadata` only when `getTokenMetadata` has no usable cached metadata.
- The balance projection still includes `token.standard` because otherwise FA1.2 tokens can be misclassified as FA2 when metadata comes from Taquito. A live spot check measured the cost at +32 compressed bytes for the 401-token account and +502 compressed bytes for the 2,024-token account.
- Cold first discovery is a deliberate trade-off not captured by the warm-refresh snapshot: a wallet with N previously unknown tokens can queue N individual targeted metadata lookups through Kukai's two metadata workers. Batched metadata retrieval or conditional cold-import projection should be evaluated before claiming cold-import total-byte improvement.
- Counter-based skipping requires a dedicated correctness design. TzKT increments account `tokenTransfersCount` on every token-balance mutation path, including reorg revert and retroactive ledger backfill, but an unfinalized count must remain pending until the finality-clamped delta watermark reaches the level where that count was observed.
- A delta query using `lastLevel.gt` must not keep `balance.ne=0`; otherwise balances transferred down to zero are omitted and remain stale locally.

## Next measurement layer

Before claiming a release-level total-wire-byte reduction, add a Chromium/CDP or proxy harness that measures complete cold, warm, idle and media flows, including headers, cache hits, static assets and WebSockets. Endpoint-level evidence is appropriate for this PR because the measured JSON body reduction is large and the parser behavior is directly regression-tested.
