# Twende and Twende Fleet: iPhone build 7

Build 6 is already on TestFlight, so the next upload is build 7. Nothing here has been deployed or uploaded.

## What changed
- Riders, conductors and operators can delete their account in the app.
- The privacy, help and terms pages match what the apps do.
- Twende Fleet no longer asks for background location.
- Pages say what payments do: simulated in demo mode, unavailable in production mode.

## Decide first: the live service is in demo mode

On 26 December 2026 the live Worker had `TWENDE_ENV=demo`. In that mode top-ups and payouts are simulated and
seeded demo accounts can sign in. Apple does not accept demo or test versions, so do not submit while the live
service is in this mode. Setting `TWENDE_ENV=production` makes payments unavailable and blocks demo accounts.
It also stops test-only sign-in and PIN-reset behaviour, so text messages must work first. This has not been changed.
Production mode also refuses new rider sign-ups until phone verification is built, and new fleet accounts need
approval (`signupPassenger` and `signupOperator` in `lib/service.ts`). So neither mode is ready for review today.

## Release order
1. Review the pull request and merge it into `codex/twende-ios-screen-parity`.
2. Merge that branch into `ios/2026-11-28-native-app`. The live site is deployed from there by
   `twende-cloudflare-native-api.yml`. **This merge can start a production deployment by itself**, because the
   branch also carries earlier changes under the paths that trigger it. If it does not, run that workflow.
   The app adds the new `users.deleted_at` column itself.
3. On the live site, delete a throwaway rider account and a throwaway conductor account.
4. Only then build and upload build 7 with the existing TestFlight workflow.

Do not merge these changes into `twende-cloudflare`. Cloudflare deploys that branch automatically and it lacks
the native app API, so a deployment from it would remove the API from the live site. A new commit there also
stops the iPhone signing check until `mobile/ios/source-baseline.json` is updated.

## Android
The Android apps load the same live site, so they get the web changes at step 2. They ask for location while in
use and the camera, not background location. They were not built or tested for this change.
