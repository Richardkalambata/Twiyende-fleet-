# Twende iOS

## Screen parity review branch

Both iPhone targets open the responsive Twende web screens on the configured Twende host. Review Rider sign-in, wallet, top-up, fare, map and receipts, then Fleet Operator and Conductor sign-in, dashboards and role-specific actions on an iPhone. Exercise the Rider camera scanner and Fleet bus-sign export on the device. The GitHub compile workflow builds both targets without signing or uploading them.

### Registration and review access

* Apply the additive database schema from this revision before enabling the registration endpoint. The rider challenge table uses five-minute expiry and a five-attempt limit. Only a phone digest and token digest are persisted alongside the provider reference and counters.
* Use separate Verify services for rider registration, PIN recovery and operator sign-in. Set the server variable `TWILIO_SIGNUP_SERVICE_SID` to the rider service with six-digit SMS enabled for Zambia. Registration is unavailable in production until configured. The service caps signup requests at 100 per hour across the installation.
* Confirm a new rider can receive an SMS and sign in on an installed build, including a scanned bus link. Check expiry, retry, and a changed phone. Verify Fleet registration directs operators to support for approval.
* From a clean install, sign into the isolated reviewer environment as a rider, operator and conductor. Check that each account can reach the assigned functions without access to staff phones or real customer accounts. Keep production SMS checks enabled.
* Record the tested host, database environment, source revision and installed build. Keep the public release on hold until collection and payout confirmations work with the actual provider.

## Earlier native implementation

## Status

The earlier implementation used two **native SwiftUI applications** with Apple's camera, location, notification and Keychain frameworks. It is **not a finished release**, and source configuration
must not be described as metadata verified from a signed IPA.

| Target / shared scheme | Display name | Bundle ID | Requested version | Requested build |
| --- | --- | --- | --- | --- |
| TwendeRider | Twende | com.modernmindsettechnologies.twende | 1.0.0 | 1 |
| TwendeFleet | Twende Fleet | com.modernmindsettechnologies.twendefleet | 1.0.0 | 1 |

Apple Developer membership, Team ID and public signing selectors are confirmed
by the owner. On November 28, 2026, the owner reported adding all four required
`TWENDE_IOS_` signing secrets. Their contents are not read back from GitHub;
the signing job validates the identity and profiles when it can proceed.
The official Cloudflare native API was deployed and verified on November 29,
2026. All three native routes return the expected unauthenticated JSON 401
for passenger, operator and conductor roles; `/api/health` returns 200 with
`ready: true`. The verified origin is
`https://twende-fleet-refresh.richardkalambata495.workers.dev`.
Richard must still set the repository Actions variable `TWENDE_IOS_API_ORIGIN`
before the next signed build. See
[the Cloudflare deployment evidence](../../docs/cloudflare-native-api-deployment.md)
for the exact deployed commit, version and verification limits.
No Apple account credentials are stored in the project. No App Store Connect
upload is part of the build scripts or compilation workflow.

**Richard must see and approve the full actual latest-build screenshot set
before any App Store Connect or TestFlight upload. No approval has been given.**
No screenshots from these native builds are available yet. The pending capture
inventory and evidence requirements are in
[APP_STORE_SCREENSHOTS.md](APP_STORE_SCREENSHOTS.md).

### Source provenance

The baseline is `Richardkalambata/Twiyende-fleet-` commit
`80bb407810ec88e068f4142cebc58763a2af77de`, recovered from
`twende-android-auth` (also the head of `twende-cloudflare` when inspected).
Richard confirmed the official production host is Cloudflare. Its native API
deployment from commit `619914ec560bf0ff80d62e9015b026797d71e3e0` was verified
by checkout SHA, the active Cloudflare version tag and live API probes on
November 29, 2026; the deployment evidence is linked above.
The default `main` branch and attached text snapshot are older. The native work
started on `codex/twende-native-ios-1.0.0`. The signing work continues on
`ios/2026-11-28-native-app`, based on native commit
`8cb22d229518bf7023a1003db0c7a8cd0747e10f` (both unsigned native targets compiled
successfully in GitHub Actions).

On November 28, 2026, a fresh fetch of every repository branch still showed
`twende-android-auth` and `twende-cloudflare` at `80bb407810ec88e068f4142cebc58763a2af77de`.
No newer release-source branch head was found. Its commit timestamp is
November 27, 2026 at 10:06:22 p.m. America/New_York (November 28 at 03:06:22 UTC).
The attached text snapshot identifies the older November 19 revision
`d9c77864bcb2acabb1afe466559c6e474c797257` on `cursor/twende-fare-app-c78b`.

Material changes in the recovered release source compared with that snapshot:

| Area | Older uploaded snapshot | Recovered release source |
| --- | --- | --- |
| PIN sign-in | Four-digit PINs, process-local login-attempt tracking | Six-digit PINs, database-backed rate limiting, account-status and production checks |
| Sessions | One session cookie | Separate Rider, conductor and operator cookies, role-bound session tokens and role-specific logout |
| Operator verification | No production SMS challenge implementation | Required production SMS verification, bounded challenges and PIN-proof recheck before session creation |
| PIN recovery | No recovery action module | Dedicated recovery actions and six-digit replacement PIN checks |
| Payments | Demo simulated provider | Explicit production payment guards and a separate confirmation journal; real payment provider remains unconfigured |
| Shifts | Start/end shift already existed | Transactional shift handling, assignment locking, expiration cleanup, notifications and tighter request checks |
| Android apps | No Android project in the attachment | Rider/Fleet flavors, role-aware routes and QR scanning integration |

This comparison describes repository source. The SwiftUI clients use the
recovered authentication/service contracts; they still require the native
business-flow implementation listed below. Source freshness is not proof of
full native feature parity or of the live deployment's exact revision.

`source-baseline.json` records the release and native-foundation commits.
Before signing, `check-source-baseline.py` checks the exact checked-out SHA,
both commits' ancestry, and the current remote heads of both release branches.
If either release branch changes, is missing, or cannot be checked, signing
stops so that the newer source can be reviewed and incorporated first.
The archive embeds the exact checked-out commit in `TwendeSourceCommit` inside
the signed app's `Info.plist`; verification reads it back from the exported IPA
and compares it with the workflow's source SHA. This is an auditable build
identifier, not an independent proof of every source-to-binary transformation.

### App icons

Richard approved the original Rider mark and Fleet version on December 1,
2026, then required crisp native 1024×1024 exports with solid colours. These
replace the earlier raster-resized drafts and the rejected blue/white redraws.

- Rider: original blue t on navy, with its complete rounded base.
- Fleet: the same original t in navy on blue, with FLEET in white underneath.
- Colours: blue #4D82FF, navy #081A3F and white #FFFFFF.

Both icons are rendered directly from vector masters on a 1024×1024 canvas.
No bitmap enlargement/downscaling, stretch, blur, gradients, texture or JPEG
encoding is used. The original t path is unchanged. Fleet lettering uses
clean vector outlines matching the approved layout; no external font is needed.

| App | File relative to this directory | SHA-256 |
| --- | --- | --- |
| Rider | `Twende/Rider/Assets.xcassets/AppIcon.appiconset/AppIcon-1024.png` | `060b1fa1f617d7d91c85aede1e45897259392d8b1123d4d98507d6c816409213` |
| Fleet | `Twende/Fleet/Assets.xcassets/AppIcon.appiconset/AppIcon-1024.png` | `752ee37e638a1d0740a4df07ec09cbe6f6313cf85b74e6f5a23f695252dae6aa` |

The PNGs are opaque 8-bit RGB, exactly 1024×1024, with lossless PNG encoding.
Full-size visual and pixel checks found no cropping, blur, colour noise or
ringing. Intermediate colours occur only along the normal antialiased t edge.

Vector masters and reproduction instructions are in [Branding](Branding/README.md).
Copy verified PNG bytes into the asset catalogs unchanged. Each target compiles
only its own catalog; the project generator preserves that wiring. Actual Xcode
asset compilation and the icon inside each signed app remain to be verified by
the next macOS build. Logo approval is not native screenshot approval and does
not authorize an App Store Connect or TestFlight upload.

### First iOS version numbers

Both targets intentionally use `CFBundleShortVersionString=1.0.0` and
`CFBundleVersion=1`. The Android release source currently declares Rider
`0.1.2` / versionCode `3` and Fleet `0.1.0` / versionCode `1`; these are separate
platform release sequences. Starting the first iOS release at `1.0.0` build `1`
does not select an older source revision. If that same iOS version/build has
already been uploaded for either bundle ID, use an unused higher build number
for that app before another upload. The workflow fixes and verifies the agreed
numbers and disables Xcode's automatic version/build renumbering.

## Implemented in source

- Separate Rider and Fleet targets, with operator/conductor choice in Fleet.
- Native phone/PIN login and operator SMS verification using the existing
  server-side authentication checks, not Next.js Server Action identifiers.
- Role-specific cookies stored in the device Keychain, ephemeral HTTP sessions,
  exact HTTPS-origin binding, expiry handling, and server-side logout.
- Native wallet/ride and fleet overview screens backed by a versioned JSON API.
- AVFoundation camera QR reader with permission handling and manual bus entry.
  A scanned bus is selected for review; scanning cannot execute a payment.
- Native bus/fare lookup, own-account journey records, and an explicit fare
  confirmation/request/receipt flow. Pending request IDs are saved in Keychain
  before a POST and retained across errors, retries, navigation and sign-out.
  **Real payments remain disabled by the server capability: a live provider and
  trusted wallet funding/settlement are not implemented.** A receipt without
  `fundingVerified: true` is shown as a historical record, never a boarding ticket.
- Native operator bus assignments: load owned buses/conductors, confirm a change,
  then call the ownership-checked assignment service. No assignment is changed
  while loading a screen. Reassignments end the affected active shifts.
- Native conductor ticket-code entry and explicit confirmation/request handling.
  **Paid-ticket verification remains disabled until trusted live funding exists.**
  The legacy service's recorded `verified` status is not proof of live payment.
- Core Location and a native MapKit view. Conductor shift location submission
  uses the existing assigned-bus and active-shift server checks.
- Native notification list plus UserNotifications permission/APNs registration
  code. **APNs device-token registration on Twende's backend and the push sender
  are still missing. Permission approval does not mean pushes are delivered.**

## Remaining implementation and release gates

1. Confirm the production revision and deploy/review the matching native API in
   an isolated staging environment. Enable it deliberately with
   `TWENDE_NATIVE_API_ENABLED=1`. The new routes default to HTTP 503.
2. Implement the real payment provider, trusted funding/settlement and funded
   ticket verification described in `../../docs/native-payment-readiness.md`.
   Complete the native top-up, payout, registration/recovery,
   lost-and-found/support and account-deletion flows. The initial native UI is
   not yet at feature parity with the web applications. Existing production
   payment restrictions must not be bypassed to make a screen appear to work.
3. Add authenticated APNs token registration, token removal/rebinding on logout
   and account changes, a server-side sender/outbox and the approved event
   routing. Keep APNs keys on the server. Test real delivery to both apps.
4. Compile and inspect the approved Rider and Fleet app icons from their
   per-target asset catalogs in the actual macOS builds. The approved 1024×1024
   PNGs are present; archive/export verification remains required.
5. Compile with Xcode and exercise login, secure persistence, role isolation,
   camera denial, QR validation, network loss, location and shift boundaries on
   physical iPhones. An unsigned compile is not a device test.
6. Finalize privacy declarations, privacy manifests where applicable, permission
   text, account deletion, encryption declarations and reviewer access based on
   the actual complete build.
7. Verify the deployed native API and configure the API-origin variable below,
   then run the prepared signing workflow with the four owner-supplied secrets.
   A successful export is inspected by `scripts/verify-ipa.py`.
   Signing does not complete the release gates above. Uploading to TestFlight
   is a later owner action.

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
Push Notifications enabled. Neither app requests background
location. Fleet shares a conductor's location only during a shift while the app is open.

To compile without signing or Apple credentials:

```sh
bash scripts/check-build.sh
```

The GitHub workflow `Twende native iOS compile` performs this unsigned check on
macOS. It has read-only repository permission and no Apple upload/signing step.
Only a completed workflow result establishes whether that revision compiled.

## GitHub Actions signing — configured November 28, 2026

The owner confirmed Apple Developer membership, both registered bundle IDs,
and the following public signing selectors. These are workflow configuration;
the actual certificate and embedded profiles are checked when the build runs.

| Selector | Configured value |
| --- | --- |
| Apple Team ID | `559XDG3DY9` |
| Apple team / individual seller | Richard Kalambata |
| Certificate common name | `Apple Distribution: Richard Kalambata (559XDG3DY9)` |
| Rider profile name | `Twende App Store` |
| Rider profile UUID | `b42e0a4a-75d5-4ec1-b321-c9cbecea7ab1` |
| Fleet profile name | `Twende Fleet App Store` |
| Fleet profile UUID | `cbb2cffa-2547-4c09-bcf9-a7104cabac5c` |

### Required repository secrets

In [repository Settings → Secrets and variables → Actions](https://github.com/Richardkalambata/Twiyende-fleet-/settings/secrets/actions),
the workflow uses these **repository** secrets (not Codespaces or Dependabot secrets).

The owner reported all four names below as added on November 28, 2026. They do
not need to be added again unless the signing job identifies a missing or
invalid input. This table records the exact workflow contract.

| Exact secret name | Signing file or value to store privately in GitHub |
| --- | --- |
| `TWENDE_IOS_DISTRIBUTION_P12_BASE64` | Base64 of the complete password-protected `.p12` containing the distribution certificate **and its matching private key**. |
| `TWENDE_IOS_DISTRIBUTION_P12_PASSWORD` | The password for that `.p12`. |
| `TWENDE_IOS_RIDER_PROFILE_BASE64` | Base64 of the downloaded `Twende App Store` `.mobileprovision`. |
| `TWENDE_IOS_FLEET_PROFILE_BASE64` | Base64 of the downloaded `Twende Fleet App Store` `.mobileprovision`. |

Do not put these values, private keys, or signing files in source control or
chat. Base64 is an encoding, not encryption. A downloaded `.cer` alone cannot
sign: the private key generated with the certificate's CSR must also be in the
`.p12`. This workflow needs neither an Apple account password nor an App Store
Connect API key. Its keychain password is generated on the runner. An APNs
server key is separate and is not needed to sign/export these apps.

### Required non-secret repository variable

In [the Variables tab](https://github.com/Richardkalambata/Twiyende-fleet-/settings/variables/actions),
add `TWENDE_IOS_API_ORIGIN`: the approved HTTPS backend origin with the matching
native API, without a path, credentials, query, fragment, or nonstandard port.
The workflow deliberately has no assumed production-host fallback. It validates
the origin's form, then runs `scripts/check-api-origin.py` before installing any
signing identity. The three native GET routes must return the expected private
JSON 401 response for an unauthenticated caller, and `/api/health` must return
200 with `ready: true`. Redirects, homepage HTML, missing/disabled routes and
failed health checks stop signing. Requests use normal TLS verification and
send no credentials or mutation requests. The probe does not establish the
deployed source SHA, authenticated sign-in, operator SMS or working transactions;
those require the integration checks in [NATIVE_API_DEPLOYMENT.md](NATIVE_API_DEPLOYMENT.md).
The exported IPA verifier separately checks the origin embedded in each app.

### Run and download

The workflow is `.github/workflows/twende-ios-signed.yml`, named
**Twende iOS signed IPA**. A relevant push to `ios/2026-11-28-native-app`
starts it. If signing configuration is missing, it fails before installing an
identity and names every missing secret/variable in the run summary.

After verifying the backend and adding the configuration, start a run of the
latest reviewed branch revision. A job rerun uses the original run's source
commit; do not rerun an older job that lacks the new API preflight. The workflow
declares `workflow_dispatch`, but GitHub's **Run workflow** button may be absent
while the workflow exists only on this branch. In that case, publishing the
reviewed deployment-verification update to this branch starts a new push run
without changing `main`. Report that exact source SHA before starting it.

The API-readiness update uses `[skip actions]` in its commit message to honor
the owner's instruction to wait for a verified backend before running the
signed workflow. Its 49 helper tests passed locally; no new macOS build is
claimed for that update. The later build must run all checks normally.

On success, the run summary contains actual artifact download links and the
bundle ID, version, build, Team ID, profile UUID/name, certificate expiration,
certificate SHA-256 fingerprint, and IPA SHA-256. The two artifact names are:

```text
TwendeRider-1.0.0-build1-signed-<run-id>-<attempt>
TwendeFleet-1.0.0-build1-signed-<run-id>-<attempt>
```

Each downloadable ZIP contains its `.ipa` and `verified-build.json`. The IPAs
are named `TwendeRider-1.0.0-1.ipa` and `TwendeFleet-1.0.0-1.ipa`. Artifact
downloads require GitHub access and expire after the configured 30-day
retention period. These names describe future outputs; a signed download does
not exist until the run successfully exports, verifies, and saves it.

### What the workflow checks

1. Signing-helper tests pass, the recorded source is still the current release
   baseline, all four secret names are configured, and the API
   origin is a usable HTTPS-origin setting. Before any signing credentials are
   installed, the live native API and database health probes must also pass.
2. Both supplied profiles match the exact UUIDs, names, bundle IDs, iOS
   platform, team, validity dates, App Store distribution type and production
   Push Notifications entitlement. If Push Notifications was enabled after
   generating a profile, regenerate it and update the workflow's public UUID
   selector and corresponding secret.
3. A temporary macOS keychain contains exactly one usable private-key identity
   that both profiles authorize, with the expected certificate name and Team
   ID. Its actual SHA-1 selects Xcode signing; its actual SHA-256 is passed to
   the final-IPA verifier.
4. Xcode archives both native targets at `1.0.0` build `1`, then exports with
   `method=app-store-connect`, `destination=export`. There is no upload command
   and no automatic provisioning access.
5. `verify-ipa.py` examines each exported IPA, checks its code signature and
   embedded metadata/profile, and derives the actual signing-leaf fingerprint.
   The source SHA read from the signed app is compared with the exact checked-out
   commit; the workflow run URL is supplied by CI. Neither implies independent
   source-to-binary reproducibility verification.
6. Only the two verified IPAs and their public JSON reports are saved as build
   artifacts. Cleanup restores the keychain search list and removes the
   temporary identity, profiles and decoded signing material even on failure.
7. A separate Simulator job, without distribution signing secrets, then builds
   the same exact revision and `1.0.0` build `1` for actual native Welcome
   captures. These signed-out images are a partial review set. The full
   authenticated sets and Richard's approval remain pending; see
   [capture requirements](APP_STORE_SCREENSHOTS.md).

The runner does not check Apple's live certificate revocation/account state.
Successful signing does not guarantee App Store processing, review or acceptance.

### December 1 verifier correction

Run `46619132201` successfully exported Rider and passed
`codesign --verify --deep --strict`. A later `codesign` inspection failed before
the loop reached Fleet. The old helper discarded stderr and recorded no stage,
so its generic exit-status message does not establish the exact failed command
or diagnose a bad Apple certificate.

The verifier's certificate-extraction command incorrectly supplied the optional
prefix as a separate argument. It now uses `--extract-certificates=<prefix>`.
Entitlement extraction now explicitly requests `--entitlements - --xml`, the
format required by its plist parser. Reports identify the verification stage
and include bounded, sanitized codesign diagnostics on failure. All original
signature, profile, identity and fingerprint checks remain required. Portable
regression tests check these command/diagnostic defects; the real macOS run must
still verify each newly exported IPA.

Apple references: [certificate extraction](https://developer.apple.com/documentation/devicemanagement/allowing-and-denying-apps-and-binaries)
and [entitlement inspection](https://developer.apple.com/documentation/technotes/tn3125-inside-code-signing-provisioning-profiles).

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
export TWENDE_TEAM_ID='559XDG3DY9'
export TWENDE_API_ORIGIN='https://YOUR-VERIFIED-API-HOST'
export TWENDE_RIDER_PROFILE='Twende App Store'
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
mobile/ios/build/distribution/TwendeRider/export/TwendeRider-1.0.0-1.ipa
mobile/ios/build/distribution/TwendeRider/verified-build.json
mobile/ios/build/distribution/TwendeFleet/export/TwendeFleet-1.0.0-1.ipa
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
python3 -m unittest discover -s mobile/ios/tests -p 'test_*.py' -v
```

The native routes include `/api/mobile/v1/session`, `/api/mobile/v1/overview`,
`/api/mobile/v1/notifications`, `/api/mobile/v1/fares`,
`/api/mobile/v1/assignments`, and `/api/mobile/v1/tickets/verify`.
The fare-payment and ticket-verification POSTs currently return a deliberate
`503 LIVE_PAYMENTS_NOT_CONFIGURED` after authentication; they never call the
simulated provider or mutate a money ledger. Mutations require an explicit matching Origin
and bounded JSON. Existing login rate limits, operator verification, role
cookies and service-layer ownership checks remain authoritative. The new
feature flag must be enabled only for a reviewed backend deployment.

On macOS, the test command above also compiles the actual Swift models and
exercises decimal fare parsing, live-capability gates, receipt funding checks,
stable payment request identity/account scope and nullable assignment responses.
That test skips on Linux because Apple's Swift SDK is required. Authenticated
production journeys still need owner-supplied Rider, Operator (including normal
SMS verification) and Conductor review accounts; no test credentials are embedded.

## Official references checked November 28, 2026

- [Team ID](https://developer.apple.com/help/glossary/team-id/)
- [Signing identities and private keys](https://developer.apple.com/documentation/xcode/sharing-your-teams-signing-certificates)
- [App Store Connect provisioning profiles](https://developer.apple.com/help/account/provisioning-profiles/create-an-app-store-provisioning-profile)
- [Cloud-managed certificates](https://developer.apple.com/help/account/certificates/cloud-managed-certificates/)
- [APNs key creation](https://developer.apple.com/help/account/keys/create-a-private-key/)
- [Current Apple upload requirements](https://developer.apple.com/news/upcoming-requirements/)
- [GitHub-hosted macOS runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)
- [Installing signing assets on GitHub macOS runners](https://docs.github.com/en/actions/how-tos/deploy/deploy-to-third-party-platforms/sign-xcode-applications)
- [Re-running GitHub Actions jobs](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs)
- [When GitHub reads secrets](https://docs.github.com/en/actions/reference/security/secrets)
- [Workflow event and manual-run requirements](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)
- [Xcode profile location](https://developer.apple.com/documentation/xcode-release-notes/xcode-16-release-notes)
