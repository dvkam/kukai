# How long does the user's own device need?

The [first browser experiment](../README.md) ran all three participants one after another in one page. Its 582 seconds for the setup and 18 seconds per signature are the work of everyone together. This page measures only the part of the user's device, and it can be opened on other computers and phones. Owner: dvkam. [Issue #15](https://github.com/dvkam/kukai/issues/15), milestone M1 in [issue #122](https://github.com/dvkam/kukai/issues/122)

## Result on one desktop computer, 27 December 2026

AMD Ryzen 5 3600 with 12 logical processors, headless Chromium 156 on Linux (WSL 2). Ten key setups and thirty signatures, all successful. [All values](evidence/pc-2026-12-27.json)

| Seconds | Runs | Median | 9 of 10 runs stay under | Slowest |
| --- | ---: | ---: | ---: | ---: |
| Finding four prime numbers with 11 workers | 10 | 42.7 | 72.1 | 114.3 |
| Creating the key, own work | 10 | 83.1 | 83.4 | 83.4 |
| **Key ready**, calculated with a delay of 50 ms per message | 10 | 125.9 | 155.4 | 197.9 |
| Signing, own work | 30 | 8.6 | 8.7 | 8.8 |
| **Signature ready**, calculated with a delay of 50 ms per message | 30 | 8.9 | 8.9 | 9.0 |

- **The search for prime numbers depends on luck.** It took between 14 and 114 seconds. Ten runs are too few to say how often the slow cases happen.
- **The rest hardly varies.** It runs on one processor core, so more cores don't help.
- **The network matters little here.** A delay of 150 ms per message adds about half a second to a setup and 0.7 seconds to a signature. The device sends 0.6 MB and receives 0.8 MB during a setup, counted as JSON.
- **No time limit is accepted yet.** These numbers are neither a pass nor a fail, see [POC-002](../../../../docs/program/poc-scope.md#time-limits).

## How it measures

- **Prime numbers:** every worker searches on its own, and the first four numbers found are used. The first experiment searched for each participant's four numbers one after the other.
- **Own work:** the library runs each participant as a separate state machine. The page adds up the time inside the device's own steps.
- **With delay:** each participant gets its own clock. A step can start only when the message it needs has arrived. This gives the waiting time as if all participants worked at the same time and were as fast as this device. A faster server would shorten the wait.
- **Checks:** every signature is checked against the account of the key. A wrong one stops the run.

The two other participants use [fixed prime numbers](partner-primes.json). They are public test values and must never protect a real key. The device's own numbers are new in every setup.

## Not covered

- Phones, weak laptops, Safari and Firefox. Nothing here says how fast they are.
- A real network connection and separate programs. Milestone M2 adds them.
- Preparing signatures in advance, which the first experiment measured
- Whether using the first four numbers found affects security. This needs a specialist before real use.

## Run it

Use the tools listed in the [first experiment](../README.md#replay). From the repository root:

```sh
bash experiments/secp256k1-signing/browser/device/check.sh --setups 10 --signatures 30
```

To open the page on another device in the same network, serve it and visit port 8125 of this computer. Serve it only in a network you trust.

```sh
bash experiments/secp256k1-signing/browser/device/check.sh --serve 0.0.0.0
```

The page shows a table and all values as JSON. It sends nothing anywhere. If the tab was in the background, `hidden_ms` says for how long.
