# Kukai curation polling wire bytes

Measurement snapshot: `curation-2026-12-24.json`, produced by `measure_curation.py` against the production mainnet Kukai curation endpoints.

The metric is exact compressed response-body bytes as received with `Accept-Encoding: gzip`. Both requests are GETs without request bodies. Request headers, HTTP/2 HPACK, TLS/TCP framing, browser cache behavior, static assets, media, and WebSockets are excluded. Eliminating a request also removes its request headers, so the response-body-only reductions are conservative for total wire bytes.

## Measured endpoint cost

| Endpoint                                  | Compressed response | Uncompressed response |
| ----------------------------------------- | ------------------: | --------------------: |
| Explore (`/v2/explore`)                   |            11,605 B |              34,261 B |
| Discover (`/v4/discover?all=true`)        |             3,336 B |              15,869 B |
| Inherited background poll, both endpoints |            14,941 B |              50,130 B |

## Candidate behavior

- Explore remains available to the coordinator on every five-minute poll so scam-blocklist changes reach an open wallet on the existing cadence. A one-minute freshness gate only deduplicates quick reloads/extra calls; concurrent calls share one in-flight request.
- Discover is removed from the five-minute background loop. It is fetched on demand when the user opens Discover or when an empty NFT wallet auto-opens Discover, with a one-hour freshness gate.
- Cached Explore/Discover payloads still hydrate immediately from the existing localStorage cache.
- A successful response with an unchanged signature refreshes the TTL without republishing or rewriting unchanged data.
- Failed or malformed responses do not mark the data fresh, so the next eligible poll/click retries.
- Both requests use a 30-second timeout so one stalled response cannot suppress every later refresh.

## Byte impact

| Scenario                           |               Inherited |            Candidate | Reduction |
| ---------------------------------- | ----------------------: | -------------------: | --------: |
| Cold-session first background poll |   14,941 B / 2 requests | 11,605 B / 1 request |    22.33% |
| Warm session within TTL            |   14,941 B / 2 requests |     0 B / 0 requests |      100% |
| Steady-state background hour       | 179,292 B / 24 requests | 139,260 B / 12 requests |    22.33% |

Opening Discover still costs one 3,336 B compressed response when data is stale or absent. That cost is now paid on demand rather than 12 times per hour in the background. For a user who never opens Discover, those bytes are eliminated entirely.
