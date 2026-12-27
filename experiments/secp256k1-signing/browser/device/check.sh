#!/usr/bin/env bash
# Build the device page and measure this computer, or serve the page with --serve ADDRESS.
set -euo pipefail
device=$(cd "$(dirname "$0")" && pwd)
package=$(mktemp -d)
trap 'rm -rf -- "$package"' EXIT
bash "$device/../build.sh" "$package"
cp "$device"/{index.html,measure.js,worker.js,partner-primes.test-only.json} "$package"
python "$device/measure.py" "$package" "$@"
