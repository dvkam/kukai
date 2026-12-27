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
3. projected account fields plus cached token-balance state. Settled unchanged polls send no token-balance request; quiet cursors still advance to the finalized head. Every full scan includes a small unfinalized-tail scan and one finality verification scan, amortized over the 20-poll full-resync interval.

Run it with:

```bash
python3 experiments/api-wire-bytes/measure_tzkt_delta.py --output experiments/api-wire-bytes/tzkt-delta-latest.json
```

Compressed response-body bytes, amortized over 20 unchanged polls:

| Account shape | Inherited | PR #95 | Delta candidate | vs PR #95 | vs inherited |
| --- | ---: | ---: | ---: | ---: | ---: |
| empty | 107 B | 107 B | 2 B | 98.13% | 98.13% |
| small | 30,924 B | 1,789 B | 136.9 B | 92.35% | 99.56% |
| medium | 134,968 B | 3,390 B | 219.4 B | 93.53% | 99.84% |
| large | 987,075 B | 15,968 B | 936.7 B | 94.13% | 99.91% |

The same script reports a second metric, `estimated_http1_body_and_header_bytes`, because `kukai.api.tzkt.io` uses HTTP/1.1 and per-request headers dominate a 2 B empty delta response. That metric reconstructs the Python harness's HTTP/1.1 request/response headers; browser headers differ, so it is an envelope rather than exact browser wire bytes. On that basis the steady-state candidate reduction versus PR #95 is 48.10% for the empty edge case and 69.07–89.88% for token-holding accounts; reduction versus the inherited implementation is 97.07–99.82% for token-holding accounts.

Changed-event measurements are workload-dependent. The implementation advances quiet cursors without token requests, so an activity change with no token-balance mutation sends no token request at all. For an existing-row token mutation, the script dynamically measures live delta responses for accounts with rows observed in the current ten-block transfer sample, then models one immediate delta scan plus one finality verification scan. In the 2026-12-24 snapshot, the reference responses each contained one row and measured 88 compressed body bytes (790 estimated HTTP/1.1 envelope bytes); the checked-in benchmark accounts themselves had zero rows in their ten-block windows. Including both scans, measured/modelled compressed-body event reductions versus PR #95 were 21.16%, 57.22% and 75.44% for small, medium and large. The estimated HTTP/1.1 envelope reductions for those same events were 6.38%, 25.38% and 60.94%, because per-request activity headers dominate once response bodies are small. Mutations that create or delete token-balance rows change `tokenBalancesCount` and deliberately force a full scan. Cold first sync likewise requires one full balance scan plus its tail scan, so the large-account cold improvement versus PR #95 was only 2.68%; the optimization is aimed at repeated polling.

## Correctness constraints found during review

- `/accounts?address=...` does not return TzKT's synthetic `empty` account object, while `/accounts/{address}` does. The delta implementation explicitly treats an absent projected row as an unindexed account and selects only the account fields already consumed for state hashing.
- `select.values` returns positional arrays, not nested objects. The TypeScript implementation must map them explicitly and test ordering, duplicates, malformed rows and large integer strings.
- Removing embedded token metadata requires a replacement metadata lookup. Kukai fetches `/tokens?contract=...&tokenId=...&select.values=contract.address,tokenId,standard,metadata` only when `getTokenMetadata` has no usable cached metadata.
- The balance projection still includes `token.standard` because otherwise FA1.2 tokens can be misclassified as FA2 when metadata comes from Taquito. A live spot check measured the cost at +32 compressed bytes for the 401-token account and +502 compressed bytes for the 2,024-token account.
- Cold first discovery is a deliberate trade-off not captured by the warm-refresh snapshot: a wallet with N previously unknown tokens can queue N individual targeted metadata lookups through Kukai's two metadata workers. Batched metadata retrieval or conditional cold-import projection should be evaluated before claiming cold-import total-byte improvement.
- TzKT does not support deep `delegate.address` selection on `/accounts`; selecting `delegate` returns the small delegate object and is required to preserve the baker address.
- Counter-based skipping requires a dedicated correctness design. TzKT increments account `tokenTransfersCount` on every token-balance mutation path, including reorg revert and retroactive ledger backfill. An unfinalized count or full scan must remain pending until the finality-clamped delta watermark reaches the level where that state was observed.
- Rows are displayed through the indexer head so transfer latency does not regress, but rows above the finalized watermark remain provisional. They are re-read until finalized; a provisional row missing after its level finalizes is dropped because TzKT deletes rows created by reverted blocks, while rollback rewrites pre-existing rows at the reverted level.
- A delta query using `lastLevel.gt` must not keep `balance.ne=0`; otherwise balances transferred down to zero are omitted and remain stale locally.
- Ordinary delta queries intentionally omit `lastLevel.le`: if a row is rewritten in a block that lands between the account and balance responses, an upper bound would make that live row indistinguishable from a reorg deletion.
- Full scans use keyset pagination when the account can exceed one page. Quiet finalized cursor advancement prevents the first mutation after a long idle period from becoming an unbounded historical scan.

## TzKT portfolio metadata projection snapshot

`measure_metadata_projection.py` compares the inherited wholesale `token.metadata` portfolio read with the candidate nested `select.values` projection. It validates every projected value against the corresponding wholesale row before reporting byte savings. Run it with:

```bash
python3 experiments/api-wire-bytes/measure_metadata_projection.py --output experiments/api-wire-bytes/metadata-projection-latest.json
```

The checked-in `metadata-projection-wire-bytes.json` live snapshot measured compressed response bodies on 2026-12-27. The candidate reduced the portfolio metadata response from 27,919 B to 22,848 B for the small account (18.16%), from 119,491 B to 87,142 B for the medium account (27.07%), and from 861,245 B to 615,968 B for the large account (28.48%). Nested selectors add 680 request-target bytes to one portfolio GET; including that sent-byte cost, reductions were 15.63%, 26.46% and 28.39%. The empty-account endpoint row has no token rows and therefore no response reduction; the application does not start this portfolio metadata read when there are no unknown token IDs.

The projection keeps full `formats` entries because MIME lookup and model-format exceptions search the entire array, and TzKT does not document nested array-index selectors. It includes camelCase, observed capitalized `Series`/`Symbol`, and observed snake_case aliases; nulls are omitted during row reconstruction so a null camelCase value cannot shadow a real alias, and an all-null projection reconstructs as `null` rather than an empty object. Single-token `/tokens` lookups intentionally still select wholesale `metadata`: a twelve-token live sample measured 2,794 compressed response-body bytes saved by projection but 6,360 extra request-target bytes, a net 3,566-byte increase, because the long selector is not amortized across rows.

These are endpoint snapshots, not total transport wire bytes: headers, TLS/TCP framing, browser cache behavior and unrelated traffic are excluded. Elapsed-time samples are sensitive to live indexer and network state.

## TzKT activity synchronization snapshot

`measure_activity.py` compares the current `origin/production` full activity refresh (native operations, projected token transfers and projected duplicate transaction hash lookups after PR #95) with the cached incremental implementation. Run it with:

```bash
python3 experiments/api-wire-bytes/measure_activity.py --output experiments/api-wire-bytes/activity-latest.json
```

The checked-in `activity-wire-bytes.json` live snapshot measured compressed response bodies on 2026-12-26. Because PR #95 already projected transfer and lookup responses, this branch's cold full-sync change is small: 2.62–3.32% savings for small/medium benchmark accounts and a 0.52% cost for the large account (adding transfer `id`/`level` cursors can outweigh lookup deduplication there). The optimization is repeated synchronization. Incremental scans use `level.gt` finality watermarks. A scan catching up to the latest live native row cost 559–893 B versus 2,592–5,452 B for a production full refresh (69.75–88.78% reduction). A worst-case combined native+token event, including one projected single-transaction hash/block lookup, cost 880–1,213 B (57.37–82.34% reduction). Amortizing one cold full sync plus twenty such worst-case combined-event scans over the 21-sync full-resync cycle cost 1,076.7–1,406.2 B per sync (54.76–78.40% reduction). Quiet settled scans contained only empty array bodies (4 B total for the nonempty benchmark accounts at measurement time; those particular small responses were not gzip-encoded). Empty-account event reductions are reported as not applicable rather than fabricated from missing rows.

These measurements are endpoint response-body snapshots, not total transport wire bytes: headers, TLS/TCP framing, cache behavior and unrelated traffic are excluded. Event-response sizes are workload-dependent; the harness measures the latest visible live row as a concrete proxy rather than claiming a universal event size. Kukai's activity service usually skips quiet account polls before calling the indexer, so the 4 B settled-scan cost is a lower-level endpoint bound rather than the common application-level case.

## Tezos Domains lookup snapshot

`measure_lookup.py` sends the inherited and candidate Tezos Domains reverse-record queries and records exact JSON request-body bytes plus compressed response-body bytes. Run it with:

```bash
python3 experiments/api-wire-bytes/measure_lookup.py --output experiments/api-wire-bytes/lookup-wire-bytes.json
```

The 2026-12-24 snapshot in `lookup-wire-bytes.json` measured ten live domain-owning addresses. For a one-hour five-minute polling session, candidate wallet refresh TTL/in-flight dedupe reduced modeled body traffic by 91.73% for one address and 91.98% for ten addresses (12 legacy polls to 1 candidate poll). A batch of ten activity rows for the same counterparty was reduced by 56.90% after request-address deduplication and removing the unused domain `id` field. Two overlapping logical lookups for one address were reduced by 50.35% because the legacy `pendingLookups` increment evaluated to `NaN` and never deduplicated the second request. A separate 15-address probe returned 13 named rows with `first: 50`; without pagination the live API returned only its default first ten rows.

These are endpoint body measurements and deterministic client-side request-count models, not complete transport wire bytes: headers, TLS/TCP framing, cache behavior and unrelated application traffic are excluded.

## Baking Bad delegate traffic

`measure_delegate.py` compares the inherited eager `/v3/bakers` startup response with the candidate single-baker lookup used for a delegated account header:

```bash
python3 experiments/api-wire-bytes/measure_delegate.py --output experiments/api-wire-bytes/delegate-latest.json
```

The checked-in `delegate-wire-bytes.json` live snapshot measured 19,351 compressed response-body bytes for the full baker list and 322 B for one active baker. The inherited header constructed `DelegateService` on non-embedded startup, so candidate startup cost is 0 B for logged-out or undelegated sessions (100% reduction) and 322 B for a delegated account (98.34% reduction). Opening the stakers/delegate view still pays the full-list cost once; that cost is deferred, not removed.

## Next measurement layer

Before claiming a release-level total-wire-byte reduction, add a Chromium/CDP or proxy harness that measures complete cold, warm, idle and media flows, including headers, cache hits, static assets and WebSockets. Endpoint-level evidence is appropriate for this PR because the measured JSON body reduction is large and the parser behavior is directly regression-tested.
