#!/bin/bash
# Export locally with an already installed Apple Distribution identity and profiles.
# This script contains no upload/distribute command and cannot upload to App Store Connect.
set -euo pipefail
ios_root="$(cd "$(dirname "$0")/.." && pwd)"
build_number="$(awk '$1 == "CURRENT_PROJECT_VERSION" && $2 == "=" { print $3 }' "$ios_root/Config/Shared.xcconfig")"
if [[ ! "$build_number" =~ ^[1-9][0-9]*$ ]]; then
  echo 'Set CURRENT_PROJECT_VERSION to a positive integer in Config/Shared.xcconfig.' >&2
  exit 1
fi
if [[ "$(uname -s)" != Darwin ]]; then
  echo 'App Store archive/export needs macOS and Xcode. No IPA was built.' >&2
  exit 2
fi
: "${TWENDE_TEAM_ID:?Set the 10-character Apple Developer Team ID}"
: "${TWENDE_API_ORIGIN:?Set the verified HTTPS backend origin with the mobile API enabled}"
export TWENDE_RIDER_PROFILE="${TWENDE_RIDER_PROFILE:-${TWENDE_RIDER_PROFILE_UUID:-}}"
export TWENDE_FLEET_PROFILE="${TWENDE_FLEET_PROFILE:-${TWENDE_FLEET_PROFILE_UUID:-}}"
: "${TWENDE_RIDER_PROFILE:?Set the installed Rider App Store Connect profile name or UUID}"
: "${TWENDE_FLEET_PROFILE:?Set the installed Fleet App Store Connect profile name or UUID}"
export TWENDE_SIGNING_IDENTITY="${TWENDE_SIGNING_IDENTITY:-Apple Distribution}"
source_commit="$(git -C "$ios_root" rev-parse HEAD)"
if [[ ! "$source_commit" =~ ^[0-9a-f]{40}$ || ( -n "${GITHUB_SHA:-}" && "$source_commit" != "$GITHUB_SHA" ) ]]; then
  echo 'The checked-out source commit does not match the requested build revision.' >&2
  exit 2
fi
if ! git -C "$ios_root" diff --quiet || ! git -C "$ios_root" diff --cached --quiet; then
  echo 'Commit tracked source changes before exporting a signed build with an exact source identifier.' >&2
  exit 2
fi
python3 - <<'PY'
import os,re,urllib.parse
if not re.fullmatch(r'[A-Z0-9]{10}',os.environ['TWENDE_TEAM_ID']):
    raise SystemExit('Invalid Team ID.')
origin=os.environ['TWENDE_API_ORIGIN']
u=urllib.parse.urlsplit(origin)
if origin != origin.strip() or any(c.isspace() for c in origin) or u.scheme!='https' or not u.hostname or u.hostname.endswith('.invalid') or u.username or u.password or u.path not in ('','/') or u.query or u.fragment or u.port not in (None,443):
    raise SystemExit('TWENDE_API_ORIGIN must be the verified HTTPS origin, without path, credentials, query or fragment.')
PY
sdk_version="$(xcrun --sdk iphoneos --show-sdk-version)"
if [[ "${sdk_version%%.*}" -lt 27 ]]; then
  echo 'Select Xcode 27 or later with an iOS 27 or later SDK.' >&2
  exit 2
fi
python3 "$ios_root/scripts/generate-project.py"
for flavor in Rider Fleet; do
  scheme="Twende$flavor"
  profile="$TWENDE_RIDER_PROFILE"
  profile_uuid="${TWENDE_RIDER_PROFILE_UUID:-}"
  profile_name="${TWENDE_RIDER_PROFILE_NAME:-}"
  bundle_id=com.modernmindsettechnologies.twende
  if [[ "$flavor" == Fleet ]]; then
    profile="$TWENDE_FLEET_PROFILE"
    profile_uuid="${TWENDE_FLEET_PROFILE_UUID:-}"
    profile_name="${TWENDE_FLEET_PROFILE_NAME:-}"
    bundle_id=com.modernmindsettechnologies.twendefleet
  fi
  output="$ios_root/build/distribution/$scheme"
  if [[ -e "$output/$scheme.xcarchive" || -e "$output/export" ]]; then
    echo "Refusing to mix old and new exports. Move or remove the previous $scheme build/distribution output first." >&2
    exit 2
  fi
  mkdir -p "$output"
  python3 - "$output/ExportOptions.plist" "$TWENDE_TEAM_ID" "$bundle_id" "$profile" "$TWENDE_SIGNING_IDENTITY" <<'PY'
import plistlib,sys
path,team,bundle,profile,identity=sys.argv[1:]
with open(path,'wb') as f:
    plistlib.dump({'method':'app-store-connect','destination':'export','teamID':team,
        'signingStyle':'manual','signingCertificate':identity,
        'provisioningProfiles':{bundle:profile},
        'manageAppVersionAndBuildNumber':False,'uploadSymbols':False},f)
PY
  xcodebuild -quiet -project "$ios_root/Twende.xcodeproj" -scheme "$scheme" \
    -configuration Release -destination 'generic/platform=iOS' \
    -archivePath "$output/$scheme.xcarchive" \
    DEVELOPMENT_TEAM="$TWENDE_TEAM_ID" CODE_SIGN_STYLE=Manual \
    CODE_SIGN_IDENTITY="$TWENDE_SIGNING_IDENTITY" PROVISIONING_PROFILE_SPECIFIER="$profile" \
    TWENDE_API_BASE_URL="$TWENDE_API_ORIGIN" \
    TWENDE_SOURCE_COMMIT="$source_commit" \
    MARKETING_VERSION=1.0.0 CURRENT_PROJECT_VERSION="$build_number" archive
  xcodebuild -quiet -exportArchive -archivePath "$output/$scheme.xcarchive" \
    -exportOptionsPlist "$output/ExportOptions.plist" -exportPath "$output/export"
  ipa_files=("$output/export/"*.ipa)
  if [[ ${#ipa_files[@]} -ne 1 || ! -f "${ipa_files[0]}" ]]; then
    echo "Expected exactly one exported IPA for $scheme." >&2
    exit 3
  fi
  verified_ipa="$output/export/$scheme-1.0.0-$build_number.ipa"
  if [[ "${ipa_files[0]}" != "$verified_ipa" ]]; then
    mv "${ipa_files[0]}" "$verified_ipa"
  fi
  python3 - "$verified_ipa" <<'PY'
import plistlib
import re
import sys
import zipfile

with zipfile.ZipFile(sys.argv[1]) as ipa:
    app_plists = [name for name in ipa.namelist()
                  if re.fullmatch(r'Payload/[^/]+\.app/Info\.plist', name)]
    if len(app_plists) != 1:
        raise SystemExit("Expected one app Info.plist in the signed IPA.")
    info = plistlib.loads(ipa.read(app_plists[0]))

sdk = info.get("DTSDKName", "")
match = re.fullmatch(r"iphoneos(\d+)(?:\.\d+)*", sdk)
if not match or int(match.group(1)) < 27:
    raise SystemExit(f"Signed app must use the iOS 27 SDK or later; found {sdk!r}.")
print(f"Verified IPA SDK: {info['CFBundleIdentifier']} {sdk}")
PY
  verification_options=(--expected-api-origin "$TWENDE_API_ORIGIN" --source-commit "$source_commit")
  if [[ -n "$profile_uuid" ]]; then
    verification_options+=(--expected-profile-uuid "$profile_uuid")
  fi
  if [[ -n "$profile_name" ]]; then
    verification_options+=(--expected-profile-name "$profile_name")
  fi
  if [[ -n "${TWENDE_SIGNING_CERTIFICATE_SHA256:-}" ]]; then
    verification_options+=(--expected-certificate-sha256 "$TWENDE_SIGNING_CERTIFICATE_SHA256")
  fi
  if [[ -n "${TWENDE_SIGNING_CERTIFICATE_COMMON_NAME:-}" ]]; then
    verification_options+=(--expected-certificate-common-name "$TWENDE_SIGNING_CERTIFICATE_COMMON_NAME")
  fi
  if [[ -n "${TWENDE_BUILD_RUN_URL:-}" ]]; then
    verification_options+=(--build-run-url "$TWENDE_BUILD_RUN_URL")
  fi
  python3 "$ios_root/scripts/verify-ipa.py" --ipa "$verified_ipa" \
    --expected-bundle "$bundle_id" --expected-version 1.0.0 --expected-build "$build_number" \
    --expected-team "$TWENDE_TEAM_ID" "${verification_options[@]}" \
    --output "$output/verified-build.json"
done
if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
  printf 'build_number=%s\n' "$build_number" >> "$GITHUB_OUTPUT"
fi
echo 'Local exports and verification reports are under mobile/ios/build/distribution. Nothing was uploaded.'
