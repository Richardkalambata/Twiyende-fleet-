# Twende native iOS — initial implementation

## Status

This is the start of two **native SwiftUI applications**, using Apple's camera,
location, notification and Keychain frameworks. There is no WebView in this
iOS implementation. It is **not a finished release**, and source configuration
must not be described as metadata verified from a signed IPA.

| Target / shared scheme | Display name | Bundle ID | Requested version | Requested build |
| --- | --- | --- | --- | --- |
| TwendeRider | Twende | com.modernmindsettechnologies.twende | 1.0.0 | 1 |
| TwendeFleet | Twende Fleet | com.modernmindsettechnologies.twendefleet | 1.0.0 | 1 |

Apple Developer membership is confirmed by the owner. The Team ID, distribution
identity/private key and two profiles have not been supplied to this build.
No Apple account credentials are stored in the project. No App Store Connect
upload is part of the build scripts or compilation workflow.

### Source provenance

The baseline is `Richardkalambata/Twiyende-fleet-` commit
`80bb407810ec88e068f4142cebc58763a2af77de`, recovered from
`twende-android-auth` (also the head of `twende-cloudflare` when inspected).
Its GitHub Vercel status reports a completed deployment. **The currently live
production alias and its exact deployed revision have not been verified.**
The default `main` branch and attached text snapshot are older. This work is
isolated on `codex/twende-native-ios-1.0.0`.

## Implemented in source

- Separate Rider and Fleet targets, with operator/conductor choice in Fleet.
- Native phone/PIN login and operator SMS verification using the existing
  server-side authentication checks, not Next.js Server Action identifiers.
- Role-specific cookies stored in the device Keychain, ephemeral HTTP sessions,
  exact HTTPS-origin binding, expiry handling, and server-side logout.
- Native wallet/ride and fleet overview screens backed by a versioned JSON API.
- AVFoundation camera QR reader with permission handling and manual bus entry.
  A scanned bus is selected for review; scanning cannot execute a payment.
- Core Location and a native MapKit view. Conductor shift location submission
  uses the existing assigned-bus and active-shift server checks.
- Native notification list plus UserNotifications permission/APNs registration
  code. **APNs device-token registration on Twende's backend and the push sender
  are still missing. Permission approval does not mean pushes are delivered.**

## Remaining implementation and release gates

1. Confirm the production revision and deploy/review the matching native API in
   an isolated staging environment. Enable it deliberately with
   `TWENDE_NATIVE_API_ENABLED=1`. The new routes default to HTTP 503.
2. Complete the native transaction, top-up, payout, registration/recovery,
   lost-and-found/support and account-deletion flows. The initial native UI is
   not yet at feature parity with the web applications. Existing production
   payment restrictions must not be bypassed to make a screen appear to work.
3. Add authenticated APNs token registration, token removal/rebinding on logout
   and account changes, a server-side sender/outbox and the approved event
   routing. Keep APNs keys on the server. Test real delivery to both apps.
4. Add the final approved app icons to per-target asset catalogs. No replacement
   logo or final App Store icon was invented in this implementation.
5. Compile with Xcode and exercise login, secure persistence, role isolation,
   camera denial, QR validation, network loss, location and shift boundaries on
   physical iPhones. An unsigned compile is not a device test.
6. Finalize privacy declarations, privacy manifests where applicable, permission
   text, account deletion, encryption declarations and reviewer access based on
   the actual complete build.
7. Configure signing, archive/export both apps, then inspect the actual IPAs with
   `scripts/verify-ipa.py`. Uploading to TestFlight is a later owner action.

## Open the project on a Mac

Use Xcode 26 or later with an iOS 26 or later SDK. The source currently targets
iPhone with iOS 17 or later; that is this implementation's deployment choice,
not Apple's minimum deployment requirement.

```sh
cd mobile/ios
python3 scripts/generate-project.py
cp Config/Local.xcconfig.example Config/Local.xcconfig
open Twende.xcodeproj
```

Set your team and verified API origin in `Config/Local.xcconfig`. The default
API origin is deliberately invalid and the app shows a configuration message.
Do not point it at a production host until the required API exists there.
Select `TwendeRider` or `TwendeFleet`. In Signing & Capabilities, select your
team and enable automatic signing. Register the two explicit identifiers with
Push Notifications enabled. Fleet declares background location only for active
conductor shifts; Rider does not request that capability.

To compile without signing or Apple credentials:

```sh
bash scripts/check-build.sh
```

The GitHub workflow `Twende native iOS compile` performs this unsigned check on
macOS. It has read-only repository permission and no Apple upload/signing step.
Only a completed workflow result establishes whether that revision compiled.

## Apple account information to collect

| Item | Where to find it | Purpose |
| --- | --- | --- |
| Team ID and team name | developer.apple.com/account → Membership details | Select the correct signing team. Team ID is 10 characters. |
| Both explicit App IDs | Certificates, Identifiers & Profiles → Identifiers | Must match the two IDs in the table above; enable Push Notifications. |
| Local Apple Distribution identity | Xcode → Settings → Accounts → team → Manage Certificates | Certificate **and its private key** are needed for manual signing. |
| Two App Store Connect profiles | Certificates, Identifiers & Profiles → Profiles → + → Distribution → App Store Connect | One per app, matching its ID, capabilities, team and distribution certificate. |
| APNs key and Key ID | Certificates, Identifiers & Profiles → Keys → Apple Push Notification service | Backend push delivery; choose topic/environment scope covering both apps as needed. |

For automatic signing on your own Mac, sign into Apple in Xcode; exporting keys
to this chat is unnecessary. For manual CI, export the local distribution
identity as a password-protected `.p12` from Xcode's certificate manager and
put it, its password, and both profiles in the build service's protected secret
storage. A downloaded `.cer` alone cannot sign an app. A cloud-managed
certificate does not provide an exportable private key for arbitrary CI.

An App Store Connect API key is optional for workflows that need API-based
provisioning or later upload. It is separate from an APNs key and is not needed
for this manual export workflow with installed signing assets. No Apple
password, 2FA code or private-key contents should be pasted into source or chat.

## Manual local archive/export

After the implementation/release gates above are resolved, install the correct
distribution identity and both profiles on the Mac. Set these nonsecret
selectors in that Mac's shell:

```sh
export TWENDE_TEAM_ID='YOURTEAMID'
export TWENDE_API_ORIGIN='https://YOUR-VERIFIED-API-HOST'
export TWENDE_RIDER_PROFILE='Twende Rider App Store'
export TWENDE_FLEET_PROFILE='Twende Fleet App Store'
# Optional: an unambiguous installed certificate identity selector.
export TWENDE_SIGNING_IDENTITY='Apple Distribution'
bash scripts/archive-export.sh
```

The script archives each target at version `1.0.0` build `1`, exports using
`method=app-store-connect` and **`destination=export`**, and runs verification.
`destination=export` saves locally. It is not an upload. These are distribution
IPAs; installation on an ordinary iPhone is through TestFlight after a later
upload, not by tapping an App Store-signed IPA download.

Expected output paths, **only after a successful export**, are:

```text
mobile/ios/build/distribution/TwendeRider/export/*.ipa
mobile/ios/build/distribution/TwendeRider/verified-build.json
mobile/ios/build/distribution/TwendeFleet/export/*.ipa
mobile/ios/build/distribution/TwendeFleet/verified-build.json
```

`verify-ipa.py` extracts the bundle ID, version and build from the app inside
the IPA, validates the signature, inspects the embedded profile and extracts
the fingerprint of the **actual signing leaf certificate**. It also records
the IPA's SHA-256 checksum. It does not predict Apple's processing or App
Review decision and does not check Apple's live certificate revocation state.

## Backend API checks

From the repository root:

```sh
npm ci --ignore-scripts --no-audit --no-fund
npm run typecheck
node --test tests/mobile-api-request.test.mjs
```

The new routes are `/api/mobile/v1/session`, `/api/mobile/v1/overview`, and
`/api/mobile/v1/notifications`. Mutations require an explicit matching Origin
and bounded JSON. Existing login rate limits, operator verification, role
cookies and service-layer ownership checks remain authoritative. The new
feature flag must be enabled only for a reviewed backend deployment.

## Official references checked November 28, 2026

- [Team ID](https://developer.apple.com/help/glossary/team-id/)
- [Signing identities and private keys](https://developer.apple.com/documentation/xcode/sharing-your-teams-signing-certificates)
- [App Store Connect provisioning profiles](https://developer.apple.com/help/account/provisioning-profiles/create-an-app-store-provisioning-profile)
- [Cloud-managed certificates](https://developer.apple.com/help/account/certificates/cloud-managed-certificates/)
- [APNs key creation](https://developer.apple.com/help/account/keys/create-a-private-key/)
- [Current Apple upload requirements](https://developer.apple.com/news/upcoming-requirements/)
- [GitHub-hosted macOS runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)
