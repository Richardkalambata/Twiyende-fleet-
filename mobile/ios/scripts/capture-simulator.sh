#!/bin/bash
# Capture real signed-out native UI after both distribution IPAs are verified.
# Simulator companions are separate builds; no Apple distribution key is used.
set -euo pipefail
ios_root="$(cd "$(dirname "$0")/.." && pwd)"
if [[ "$(uname -s)" != Darwin ]]; then
  echo 'Native Simulator captures require macOS and Xcode. No screenshot was captured.' >&2
  exit 2
fi
exec python3 "$ios_root/scripts/capture-simulator.py"
