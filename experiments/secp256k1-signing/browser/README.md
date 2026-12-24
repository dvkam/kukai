# secp256k1 user-quorum signing in Chromium

Can the A1 secp256k1 candidate generate a two-of-three key and sign Ethereum and Base transactions with only the user's device and recovery shares in a browser? This experiment runs the same pinned CGGMP24 0.7.0-alpha.3 protocol as the native suite. Three participants contribute to dealerless key generation. Each participant's four safe primes are generated in a dedicated Web Worker. The main page then simulates the protocol rounds in one WebAssembly instance, drops the service package, and keeps only the device and recovery shares. Owner: dvkam. [Issue #15](https://github.com/dvkam/kukai/issues/15)

| Case | Expected | Observed | Status and evidence |
| --- | --- | --- | --- |
| Dealerless setup and user-quorum reconstruction | The reconstructed scalar produces the shared public key after the service package is dropped, and the retained identifiers are device and recovery. | Both assertions passed. | Passed · [run](evidence/latency-2026-12-24.json) |
| Ethereum user quorum | The signed EIP-1559 encoding recovers the shared account; changing the value or chain ID does not. | All positive and negative assertions passed in every sample. | Passed · [run](evidence/latency-2026-12-24.json) |
| Base user quorum | The signed EIP-1559 encoding recovers the shared account; changing the value or chain ID does not. | All positive and negative assertions passed in every sample. | Passed · [run](evidence/latency-2026-12-24.json) |
| One presignature use | A fresh presignature set verifies once for an Ethereum transfer, and local issue plus combination is measured separately. | Every sample passed. Reuse resistance is tested by the native exploit and metadata-store suites, not by reusing browser state. | Passed · [run](evidence/latency-2026-12-24.json) |
| Browser entropy unavailable | Signing stops when the browser refuses randomness. | The browser called the failing entropy source and the sample trapped in WASM. | Passed · [run](evidence/latency-2026-12-24.json) |
| Network isolation | The experiment needs only its routed JavaScript, worker and WASM bytes. | The browser made no unexpected page requests and reported no page errors. | Passed · [run](evidence/latency-2026-12-24.json) |
| Physical iPhone and distributed deployment | Measure the same paths on the reference device and across authenticated separate parties. | Hardware, real transport, service-database transactions and memory-erasure evidence remain outstanding. | Deferred |

All roles share the page's honest in-memory delivery of protocol messages. Worker-generated secret prime material is serialized only as experiment input to that simulator. The `round-based` simulator polls one participant state machine at a time in the single WASM instance, so interactive timings are serialized aggregate computation across the user quorum. They directly describe this service-free in-browser drill; they are conservative inputs to, not measurements of, a split deployment whose participants compute in parallel. This experiment does not establish authenticated transport, malicious-participant behavior, persistent storage, memory erasure, or a production browser boundary. Keys are temporary and hold no assets. No transaction is broadcast.

## Replay

Use Linux x86_64, Python 3.12, Chrome or Chromium, curl, tar and the Rust toolchain below. Run from the repository root. Set `CHROME_BIN` for a nonstandard browser path. Set `WASM_BINDGEN_ARCHIVE` to reuse the release archive. The script verifies the same pinned digest in both cases.

```sh
rustup toolchain install 1.100.0 --profile minimal --component clippy --target wasm32-unknown-unknown
python -m pip install -r requirements-ci.txt
bash experiments/secp256k1-signing/browser/check.sh
```

The script builds the locked Rust dependencies in a fresh target directory and runs the optimized module with Playwright. It records the tool versions and the SHA-256 digests of the lockfile and pre-binding WASM on stderr. The JSON report includes the digests of the JavaScript, worker and WASM bytes served to the browser. The browser supplies fresh randomness for every protocol execution. [Build and run record](evidence/run.json)

The default smoke generates one key and runs one cold sample, one warm-up sample, and one measured sample. Each sample signs synthetic Ethereum and Base transfers, then generates and consumes one fresh presignature set. The default is a correctness smoke because safe-prime generation is slow and probabilistic. Run the following command for the recorded local measurement after other builds and benchmarks finish.

```sh
bash experiments/secp256k1-signing/browser/check.sh --warmups 2 --samples 10 \
  > latency.json 2> build.txt
```

The measured key is generated once. This matches signing latency after wallet setup; it is not a distribution of key-generation latency. Every signing or presignature-generation execution creates fresh protocol randomness, execution identifiers and nonce material. The two transaction bodies are fixed synthetic inputs, but their signatures are not reused. No safe primes, key packages, nonces, presignatures or reconstructed secrets are reused across protocol executions or written to disk.

Interactive signing covers CGGMP24 nonce generation through aggregation. Ethereum address recovery, negative controls and signature serialization checks fall outside the reported interval. Presignature generation covers the interactive generation protocol. Presignature issue covers local partial-signature creation and combination only. Safe-prime wall time starts before the three workers are created and ends when all worker results arrive; per-worker times are reported separately. Core DKG, auxiliary protocol and reconstruction use the browser performance clock in the main page.

For each repeated metric, the warm summary reports the median, range and nearest-rank p50, p90, p95 and p99 over successful measured samples. For percentile `p` over `n` timings, take the one-based element at `ceil(n × p / 100)` from the ascending order. A failed sample ends the run and the report counts the remaining measured attempts as skipped. The final entropy control confirms that a browser randomness failure traps in WASM. The report contains timings, platform and build metadata, and verification outcomes.

## Recorded latency, December 24, 2026

Chromium 156 on Linux x86_64 completed the setup, one cold sample, two warm-ups and ten measured samples. All positive signature checks, changed-value and changed-chain controls, one-use presignature checks and the entropy control passed. The browser made no unexpected requests and reported no page errors. [Raw samples, package hashes and host details](evidence/latency-2026-12-24.json)

The key setup measurements below are single observations, not percentiles. Worker generation is parallel across participants, but each participant generates four primes sequentially through the pinned public API.

| Setup phase, milliseconds | Observed |
| --- | ---: |
| Core distributed key generation | 24.0 |
| Safe-prime worker wall time | 591398.2 |
| Auxiliary protocol | 335119.5 |
| User-quorum reconstruction | 0.3 |

The per-worker safe-prime times in the raw report show the tail behavior directly. Their spread is expected because safe-prime search is probabilistic. Ten samples are enough for the order of magnitude here, not a stable tail estimate: at n=10 the nearest-rank p95 and p99 both select the maximum.

| Operation, milliseconds | p50 | p90 | p95 | p99 |
| --- | ---: | ---: | ---: | ---: |
| Ethereum interactive signing | 17953.6 | 22056.7 | 22822.3 | 22822.3 |
| Base interactive signing | 17916.4 | 20082.4 | 20199.4 | 20199.4 |
| Presignature generation | 17345.3 | 19938.3 | 23728.7 | 23728.7 |
| Presignature issue and combine | 0.6 | 0.8 | 0.8 | 0.8 |

The cold first sample took 23492.7 ms for Ethereum, 16965.5 ms for Base, 16614.2 ms for presignature generation and 0.6 ms for issue plus combination. In this serialized in-browser boundary, core DKG, safe primes and the auxiliary protocol together took 926541.7 ms, about 15 times the 60-second onboarding target. That is a direct local drill result, not a distributed-deployment p90.

These are local cryptographic timings in headless Chromium with four logical CPUs. They do not include network transport, user approval, persistent storage, or iPhone hardware. The high interactive cost means a user cannot wait for ordinary CGGMP24 signing or presignature generation in this browser experiment. Presignatures only shift similar generation work before the request; they do not reduce total computation. Native measurement of CGGMP24's optional multiexponentiation tables did not change that order of magnitude and greatly increased serialized key-share size, so it is not a substitute for the latency decision. A presignature policy would therefore need generation to finish in advance and strict single-use persistence. The separate metadata fixture tests those necessary safety rules. [Performance tracker](https://github.com/dvkam/kukai/issues/52)
