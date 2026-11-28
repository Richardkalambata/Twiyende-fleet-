#!/bin/bash
set -euo pipefail
ios_root="$(cd "$(dirname "$0")/.." && pwd)"
if [[ "$(uname -s)" != Darwin ]]; then
  echo 'An unsigned iOS compile still needs macOS and Xcode. No app was built.' >&2
  exit 2
fi
python3 "$ios_root/scripts/generate-project.py"
xcodebuild -version
sdk_version="$(xcrun --sdk iphoneos --show-sdk-version)"
if [[ "${sdk_version%%.*}" -lt 26 ]]; then
  echo 'Select Xcode 26 or later with an iOS 26 or later SDK.' >&2
  exit 2
fi
schemes=(TwendeRider TwendeFleet)
if [[ $# -gt 0 ]]; then
  case "$1" in TwendeRider|TwendeFleet) schemes=("$1");; *) echo 'Use TwendeRider or TwendeFleet.' >&2; exit 2;; esac
fi
for scheme in "${schemes[@]}"; do
  xcodebuild -project "$ios_root/Twende.xcodeproj" -scheme "$scheme" \
    -configuration Release -destination 'generic/platform=iOS' \
    -derivedDataPath "$ios_root/build/$scheme" \
    CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO build
done
echo 'Unsigned compile finished. These products are not signed IPAs and cannot be submitted to TestFlight.'
