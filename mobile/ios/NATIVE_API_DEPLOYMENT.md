# Native API deployment history and integration checks

## Current status — November 29, 2026

The native API is now deployed and verified on the official production origin:
`https://twende-fleet-refresh.richardkalambata495.workers.dev`.
[Cloudflare deployment evidence](../../docs/cloudflare-native-api-deployment.md)
records source commit `619914ec560bf0ff80d62e9015b026797d71e3e0`, the active
version and successful public probes. All three valid-role native GETs return
the expected JSON 401, and health returns 200 with `ready: true`.
Richard can set this exact origin as the repository Actions variable
`TWENDE_IOS_API_ORIGIN`; the signing workflow reads `vars.TWENDE_IOS_API_ORIGIN`.

The investigation below is historical. Its missing-route findings and Vercel
access discussion are superseded by the confirmed Cloudflare deployment.
Authenticated sign-in, business transactions and the other integration checks
remain separate. No App Store Connect or TestFlight upload is authorized until
Richard has seen and approved both complete actual latest-build screenshot sets.

## Historical verified status — November 28, 2026

At that time there was **no verified production value** for the GitHub repository
variable `TWENDE_IOS_API_ORIGIN`. A working homepage alone was insufficient.
The owner has reported all four signing secrets as added; the backend origin
is a separate prerequisite.

Read-only public HTTPS probes were repeated at 7:18 p.m. America/New_York on
November 28, 2026 (`2026-11-29T00:18:22Z`). No credentials were sent, no redirects
were followed, and no login, SMS or mutation requests were made.

| Public origin | Session GET | Overview GET | Notifications GET | Health GET |
| --- | --- | --- | --- | --- |
| `https://twende-zm.vercel.app` | 404 | 404 | 404 | 404 |
| `https://twende-fleet-refresh.richardkalambata495.workers.dev` | 404 | 404 | 404 | 200, `ready: true` |

The three native paths are `/api/mobile/v1/session?role=passenger`,
`/api/mobile/v1/overview?role=passenger` and
`/api/mobile/v1/notifications?role=passenger`. The health path is `/api/health`.
Both homepages returned 200 in earlier checks during the same investigation.
The Cloudflare health result establishes only its existing database probe;
it does not establish that the native routes are deployed.

## Source to deploy

Repository: `Richardkalambata/Twiyende-fleet-`.
Native/signing branch: `ios/2026-11-28-native-app`.

The recovered release baseline is
`80bb407810ec88e068f4142cebc58763a2af77de`. A fresh remote fetch on November 28
still found both `twende-android-auth` and `twende-cloudflare` at that revision.
The native/API implementation is already present in the branch at
`3b80b0a4ff1d77192d727b1d336ba014d4609796`; subsequent API-probe documentation
and workflow changes do not replace that implementation with the old snapshot.
Record the full reviewed branch-head SHA before deployment and before signing.

Relative to the recovered release baseline, the backend additions are:

- `app/api/mobile/v1/session/route.ts`
- `app/api/mobile/v1/overview/route.ts`
- `app/api/mobile/v1/notifications/route.ts`
- `lib/mobile/request.ts`
- `lib/mobile/README.md`

These routes run in the Node.js runtime and call the existing authentication,
operator verification, data and notification services. They are not static
files and cannot be enabled by changing the iOS API-origin variable alone.
There is no new schema migration or dependency introduced by these native API
files. That does not prove an older deployment's database is already at the
recovered release baseline: check the existing schema/migration state first.

## Access and configuration required

The GitHub Vercel status links identify the candidate project as
`twende-fleet-refresh`, under team `richardkalambata495-6444s-projects`
(`team_imCb0rMAFuVpSbYQ2E8mjQIa`). The current Vercel connection lists that team
but no accessible projects. Direct reads of the expected project and the
`twende-zm.vercel.app` deployment return not-found responses. The local CLI's
identity check reports `login_required`. The cause of the project visibility
problem is not established. Access to the correct existing project must be
restored before its production domain, deployed SHA, environment or deployment
can be verified. Do not create a replacement project or move a domain by guess.

Keep the existing backend secrets in the hosting service. No values belong in
chat, GitHub source or the iOS app. Verify these settings in the intended
deployment environment:

| Setting | Requirement |
| --- | --- |
| Node.js runtime | A supported runtime satisfying `package.json`'s Node.js `>=22` requirement |
| `TWENDE_NATIVE_API_ENABLED` | `1` to enable the native routes; without it the deployed handlers deliberately return 503 |
| `TWENDE_ENV` | `production` for the production backend; retain production authentication and payment restrictions |
| `DATABASE_URL` | Existing correct PostgreSQL database, with the required release schema; production code requires exactly one `sslmode=verify-full` and rejects `uselibpqcompat` |
| `TWILIO_VERIFY_SERVICE_SID` | Existing production operator SMS verification service |
| `TWILIO_API_KEY` | Existing backend Twilio credential |
| `TWILIO_API_SECRET` | Existing backend Twilio credential |

Other existing backend settings must be preserved. These names do not mean
their current values are missing; access is needed to check the deployment.
Use an isolated test database and approved non-demo test accounts for initial
integration, as required by `lib/mobile/README.md`. Exercise production rules
in that environment; do not switch to demo mode to bypass operator SMS or
payment restrictions. If baseline migrations are actually needed, review them
first and use the separate `TWENDE_MIGRATION_DATABASE_URL` migration credential,
not an automatic schema reset or a blind migration of the live database.

## Deployment and verification order

1. Restore access to the existing project. Confirm its owner/team, project ID,
   production alias, current deployment SHA and database environment. Confirm
   that the intended branch contains the current recovered release baseline;
   review a newer release head if either tracked release branch has advanced.
2. Prepare a deployment of the exact reviewed native/API commit with the
   environment settings above. First exercise it against an isolated test
   database. Keep its source SHA and deployment URL as evidence.
3. Run the read-only probe against that deployment's direct origin:

   ```sh
   TWENDE_API_ORIGIN='https://YOUR-VERIFIED-API-HOST' \
     python3 mobile/ios/scripts/check-api-origin.py
   ```

   The three native routes must return 401 JSON
   `{"ok":false,"message":"Sign in to continue."}`, with `private, no-store`,
   `Vary: Cookie` and `X-Content-Type-Options: nosniff`. Health must return 200
   JSON with `ready: true`. A 401 here is expected because these probes do not
   sign in. Homepage success, HTML authentication pages, redirects, 404 or 503
   do not pass. Do not disable TLS verification or add deployment-protection
   bypass credentials to the production app.
4. With approved Rider, conductor and operator test accounts, verify native
   phone/PIN sign-in, actual operator SMS completion, session restoration,
   role isolation, scoped overview/notifications, logout/revocation and the
   conductor assignment/shift/location boundaries. Confirm that the deployed
   request URL/Host/Origin behavior works with the real native URLSession
   client. The read-only probe cannot prove these authenticated behaviors.
5. Deploy the reviewed revision to the verified production project using its
   production settings. Repeat the public probes and appropriate account
   checks on the actual final production origin. Record the deployment's SHA.
   Changing a Vercel environment variable requires a new deployment before
   the running deployment receives the change; scope it to the intended
   environment.
6. Only then set `TWENDE_IOS_API_ORIGIN` in GitHub repository **Settings →
   Secrets and variables → Actions → Variables** to that final HTTPS origin,
   without `/api/mobile/v1`, a trailing slash, credentials, query or fragment.
   The four signing secrets already reported by the owner are separate.
7. Publish the exact build branch/SHA, then run the latest signed workflow.
   It repeats the source/configuration/API checks before installing signing
   credentials. Both apps remain configured for version `1.0.0`, build `1`.
   Actual bundle/version/build, embedded origin/source SHA, profile, signing
   leaf SHA-256 and IPA SHA-256 are read back from the successful exports.
8. Capture the current native screens using approved test data and record the
   build provenance. Follow `APP_STORE_SCREENSHOTS.md`. Show all actual PNGs
   to Richard. **No App Store Connect or TestFlight upload is authorized until
   Richard has seen and explicitly approved the screenshot set.**

## Limits that deployment does not resolve

A passing public probe confirms only the enabled unauthenticated API boundary
and the existing database health check. It does not identify the deployed
source revision or test sign-in, SMS, full native functionality or Apple
acceptance. The GitHub workflow continues to export locally only.

The native implementation is still a foundation: complete transaction and
account flows, the APNs backend/sender and final approved app icons remain
release work. The initial API does not enable real money movement or deliver
push notifications. A signed IPA must not be represented as a completed
App Store release merely because export succeeds.

Full authenticated screenshot capture additionally needs working test
accounts/assignments, approved non-sensitive data and the capture harness.
The existing compile workflow is not a screenshot workflow. A Simulator
capture must be labelled as a capture of a Simulator companion build at the
same source SHA/version; it is not a capture of the distribution IPA binary.

## References

- [Native API contract](../../lib/mobile/README.md)
- [Vercel environment variables](https://vercel.com/docs/environment-variables)
- [Vercel deployment promotion](https://vercel.com/docs/deployments/promoting-a-deployment)
