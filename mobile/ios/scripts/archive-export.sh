#!/bin/bash
# Export locally with an already installed Apple Distribution identity and profiles.
# This script contains no upload/distribute command and cannot upload to App Store Connect.
set -euo pipefail
ios_root="$(cd "$(dirname "$0")/.." && pwd)"
if [[ "$(uname -s)" != Darwin ]]; then
  echo 'App Store archive/export needs macOS and Xcode. No IPA was built.' >&2
  exit 2
fi
: "${TWENDE_TEAM_ID:?Set the 10-character Apple Developer Team ID}"
: "${TWENDE_API_ORIGIN:?Set the verified HTTPS backend origin with the mobile API enabled}"
: "${TWENDE_RIDER_PROFILE:?Set the installed Rider App Store Connect profile name or UUID}"
: "${TWENDE_FLEET_PROFILE:?Set the installed Fleet App Store Connect profile name or UUID}"
export TWENDE_SIGNING_IDENTITY="${TWENDE_SIGNING_IDENTITY:-Apple Distribution}"
python3 - <<'PY'
import os,re,urllib.parse
if not re.fullmatch(r'[A-Z0-9]{10}',os.environ['TWENDE_TEAM_ID']):
    raise SystemExit('Invalid Team ID.')
u=urllib.parse.urlsplit(os.environ['TWENDE_API_ORIGIN'])
if u.scheme!='https' or not u.hostname or u.hostname.endswith('.invalid') or u.username or u.password or u.path not in ('','/') or u.query or u.fragment:
    raise SystemExit('TWENDE_API_ORIGIN must be the verified HTTPS origin, without path, credentials, query or fragment.')
PY
sdk_version="$(xcrun --sdk iphoneos --show-sdk-version)"
if [[ "${sdk_version%%.*}" -lt 26 ]]; then
  echo 'Select Xcode 26 or later with an iOS 26 or later SDK.' >&2
  exit 2
fi
python3 "$ios_root/scripts/generate-project.py"
for flavor in Rider Fleet; do
  scheme="Twende$flavor"
  profile="$TWENDE_RIDER_PROFILE"
  bundle_id=com.modernmindsettechnologies.twende
  if [[ "$flavor" == Fleet ]]; then
    profile="$TWENDE_FLEET_PROFILE"
    bundle_id=com.modernmindsettechnologies.twendefleet
  fi
  output="$ios_root/build/distribution/$scheme"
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
  xcodebuild -project "$ios_root/Twende.xcodeproj" -scheme "$scheme" \
    -configuration Release -destination 'generic/platform=iOS' \
    -archivePath "$output/$scheme.xcarchive" \
    DEVELOPMENT_TEAM="$TWENDE_TEAM_ID" CODE_SIGN_STYLE=Manual \
    CODE_SIGN_IDENTITY="$TWENDE_SIGNING_IDENTITY" PROVISIONING_PROFILE_SPECIFIER="$profile" \
    TWENDE_API_BASE_URL="$TWENDE_API_ORIGIN" \
    MARKETING_VERSION=1.0.0 CURRENT_PROJECT_VERSION=1 archive
  xcodebuild -exportArchive -archivePath "$output/$scheme.xcarchive" \
    -exportOptionsPlist "$output/ExportOptions.plist" -exportPath "$output/export"
  ipa_files=("$output/export/"*.ipa)
  if [[ ${#ipa_files[@]} -ne 1 || ! -f "${ipa_files[0]}" ]]; then
    echo "Expected exactly one exported IPA for $scheme." >&2
    exit 3
  fi
  python3 "$ios_root/scripts/verify-ipa.py" --ipa "${ipa_files[0]}" \
    --expected-bundle "$bundle_id" --expected-version 1.0.0 --expected-build 1 \
    --expected-team "$TWENDE_TEAM_ID" --output "$output/verified-build.json"
done
echo 'Local exports and verification reports are under mobile/ios/build/distribution. Nothing was uploaded.'
