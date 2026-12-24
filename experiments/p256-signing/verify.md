# Run the Tezos tz3 (P-256) admission experiment

Run these commands from the repository root. All tests use temporary keys and never broadcast a transaction.

## Native and WASM checks

```sh
rustup toolchain install 1.100.0 --profile minimal --target wasm32-unknown-unknown --component rustfmt --component clippy
cargo +1.100.0 fmt --manifest-path experiments/p256-signing/Cargo.toml -- --check
cargo +1.100.0 clippy --release --manifest-path experiments/p256-signing/Cargo.toml --locked --all-targets -- -D warnings
cargo +1.100.0 clippy --locked --lib --release --target wasm32-unknown-unknown --manifest-path experiments/p256-signing/Cargo.toml -- -D warnings
cargo +1.100.0 test --release --manifest-path experiments/p256-signing/Cargo.toml --locked --test tz3_admission -- --nocapture
```

Expect all three `tz3_admission` tests to pass. Safe-prime generation and auxiliary setup can take ~2 minutes on a shared host. Use `--release` and do not cache or reuse test primes, key shares, nonces, or presignatures across runs.

## Offline unilateral-exit replay (private Linux network namespace)

```sh
cargo +1.100.0 build --release --locked --example exit_tz3_fixture --example exit_tz3_transfer --manifest-path experiments/p256-signing/Cargo.toml
parent_net=$(stat -Lc %i /proc/self/ns/net)
unshare --user --map-root-user --net -- python3 experiments/p256-signing/exit/check_tz3.py \
  experiments/p256-signing/target/release/examples "$(command -v node)" --parent-net-inode "$parent_net"
```
