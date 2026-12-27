#!/usr/bin/env bash
# Build the device page and measure this computer, or serve the page with --serve ADDRESS.
# DEVICE_PAGE keeps the built page in that directory, so that it can be opened on another system.
set -euo pipefail
device=$(cd "$(dirname "$0")" && pwd)
package=${DEVICE_PAGE:-}
if [[ -z "$package" ]]; then
  package=$(mktemp -d)
  trap 'rm -rf -- "$package"' EXIT
fi
bash "$device/../build.sh" "$package"
cp "$device"/{index.html,measure.js,worker.js,partner-primes.test-only.json} "$package"
python "$device/measure.py" "$package" "$@"
