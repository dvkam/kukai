#!/usr/bin/env bash
# Replay the browser experiment.
set -euo pipefail
browser=$(cd "$(dirname "$0")" && pwd)
package=$(mktemp -d)
trap 'rm -rf -- "$package"' EXIT
bash "$browser/build.sh" "$package"
cp "$browser/prime-worker.js" "$package/prime-worker.js"
python "$browser/run.py" "$package" "$@"
