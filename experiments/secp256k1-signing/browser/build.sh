#!/usr/bin/env bash
# Build the WASM package into the given directory with the Linux x86_64 wasm-bindgen release.
set -euo pipefail
out=${1:?usage: build.sh OUTPUT_DIRECTORY}
experiment=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
tool=wasm-bindgen-0.2.108-x86_64-unknown-linux-musl
if [[ -n "${WASM_BINDGEN_ARCHIVE:-}" ]]; then
  cp -- "$WASM_BINDGEN_ARCHIVE" "$work/$tool.tar.gz"
else
  curl -fsSL --retry 3 "https://github.com/wasm-bindgen/wasm-bindgen/releases/download/0.2.108/$tool.tar.gz" -o "$work/$tool.tar.gz"
fi
(cd "$work" && echo "d15d7e476feec78d0ec9edc27b8f77279ec7a3e6227756e7036e5cd2066800f4  $tool.tar.gz" | sha256sum --check >&2)
tar -xzf "$work/$tool.tar.gz" -C "$work" "$tool/wasm-bindgen"
# Safari gives workers a small stack, and one function of this library recursed more than a thousand times.
# The patch turns it into a loop. Everything else is built from the locked versions.
cp -r "$experiment"/{Cargo.toml,Cargo.lock,src} "$work"
cargo +1.100.0 fetch --locked --manifest-path "$work/Cargo.toml"
library=$(cargo +1.100.0 metadata --locked --offline --format-version 1 --manifest-path "$work/Cargo.toml" |
  python3 -c 'import json, pathlib, sys
print(next(pathlib.Path(p["manifest_path"]).parent for p in json.load(sys.stdin)["packages"] if p["name"] == "fast-paillier"))')
cp -r "$library" "$work/fast-paillier"
patch --batch --fuzz=0 --strip=1 --directory "$work/fast-paillier" < "$experiment/browser/fast-paillier-0.4.0-jacobi-loop.patch" >&2
printf '\n[patch.crates-io]\nfast-paillier = { path = "fast-paillier" }\n' >> "$work/Cargo.toml"
cargo +1.100.0 metadata --offline --format-version 1 --manifest-path "$work/Cargo.toml" > /dev/null
# Only the source of the patched library may differ from the reviewed lock file.
changes=$(diff "$experiment/Cargo.lock" "$work/Cargo.lock" | grep '^[<>]' || true)
expected='< source = "registry+https://github.com/rust-lang/crates.io-index"
< checksum = "049d871b672a316d3af81b19e09b8f1d412383d5534a5f5129ab152b6f7920b1"'
if [[ "$changes" != "$expected" ]]; then
  printf 'Unexpected change in Cargo.lock:\n%s\n' "$changes" >&2
  exit 1
fi

target_dir="$work/target"
flags=(--manifest-path "$work/Cargo.toml" --locked --lib --release --target wasm32-unknown-unknown --target-dir "$target_dir")
cargo +1.100.0 clippy "${flags[@]}" -- -D warnings
cargo +1.100.0 build "${flags[@]}"
wasm="$target_dir/wasm32-unknown-unknown/release/wallet_secp256k1_signing_experiment.wasm"
rustc +1.100.0 --version --verbose >&2
"$work/$tool/wasm-bindgen" --version >&2
sha256sum "$experiment/Cargo.lock" "$experiment/browser/fast-paillier-0.4.0-jacobi-loop.patch" "$wasm" >&2
"$work/$tool/wasm-bindgen" "$wasm" \
  --target web --out-dir "$out" --out-name quorum
