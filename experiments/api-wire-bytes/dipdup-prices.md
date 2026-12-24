# DipDup price polling snapshot (2026-12-24)

`measure_dipdup_prices.py` compares the inherited unfiltered five-minute DEX price refresh with filtering the token query to the contracts actually held by benchmark wallets. It also measures the optimized unfiltered query separately. The metric is raw GraphQL POST body bytes plus compressed response-body bytes; headers and transport framing are excluded. Responses are validated bidirectionally: the server-side highest-liquidity selection exactly matched the inherited client-side reduction for all 431 rows in this snapshot, and no full-scan row for a held contract was missing from a filtered scan.

Run it with:

```bash
python3 experiments/api-wire-bytes/measure_dipdup_prices.py --output experiments/api-wire-bytes/dipdup-prices-latest.json
```

| Wallet shape                 | Legacy unfiltered per poll | Contract-filtered per poll | Reduction | Hourly savings at 12 polls |
| ---------------------------- | -------------------------: | -------------------------: | --------: | -------------------------: |
| zero tokens                  |                   14,876 B |                        0 B |   100.00% |                  178,512 B |
| small (33 unique contracts)  |                   14,876 B |                    2,095 B |    85.92% |                  153,372 B |
| medium (28 unique contracts) |                   14,876 B |                    1,890 B |    87.29% |                  155,832 B |
| large (88 unique contracts)  |                   14,876 B |                    4,131 B |    72.23% |                  128,940 B |

The same snapshot measured the optimized but unfiltered server-side-selection query at 11,930 B per poll, so contract filtering accounts for most of the reduction even if a caller bypasses the coordinator. Exact `(address,tokenId)` filtering was also measured and rejected for these account shapes: request bodies scale with every held NFT token id and reached 2,302 B, 17,666 B and 98,268 B total per poll for small, medium and large respectively. Contract filtering is a deliberately larger but much cheaper superset for NFT-heavy wallets. The production query is minified, and wallets with more than 275 unique held contracts fall back to the optimized unfiltered scan because contract enumeration stops beating it at that scale. A zero-token or non-mainnet wallet sends no DipDup request. Newly discovered held contracts still trigger a filtered refresh outside the five-minute schedule so price and NFT/fungible classification do not wait for the next periodic poll.
