# Twende native API — the confirmed Cloudflare host

## Target and authorization

On November 29, 2026, Richard confirmed that the active host is **Cloudflare**
and authorized deployment of the native API and `TWENDE_NATIVE_API_ENABLED=1`
to this existing Worker:

- Worker: `twende-fleet-refresh`
- Account workers.dev subdomain: `richardkalambata495`
- Origin: `https://twende-fleet-refresh.richardkalambata495.workers.dev`
- Repository: `Richardkalambata/Twiyende-fleet-`
- Branch: `ios/2026-11-28-native-app`
- Recovered release baseline: `80bb407810ec88e068f4142cebc58763a2af77de`
- Native/API revision before adding this deployment workflow:
  `d36f52a16801f1e9ffa3361745f4db456c6558d7`

This supersedes the earlier Vercel investigation in the iOS deployment notes.
No Vercel authorization is required for this deployment. No replacement Worker,
temporary preview account, domain transfer or database migration is part of it.

The current source adds the three native route handlers and their helper to
the recovered release source. OpenNext must rebuild the complete Worker to
include them; uploading the TypeScript files individually is insufficient.

## Verified live deployment — November 29, 2026

[GitHub Actions run 46312263374](https://github.com/Richardkalambata/Twiyende-fleet-/actions/runs/46312263374)
completed successfully from source commit
`619914ec560bf0ff80d62e9015b026797d71e3e0`. The workflow read back:

- Active Cloudflare version: `0a711fa8-84fe-4876-b250-c5a89eebf348`
- Deployment: `9e404d1d-818c-4361-8175-6402003d0f2e`
- Version tag: `native-619914ec560bf0ff80d62e9015b026797d71e3e0`
- `TWENDE_NATIVE_API_ENABLED=1`
- Existing supported runtime settings and bindings preserved.

The CI live probes passed at `2026-11-29T21:29:11Z`. Independent public HTTPS
probes at `2026-11-29T21:29:54Z` through `2026-11-29T21:30:08Z`
(November 29, 4:29–4:30 p.m. America/New_York) confirmed:

| Path | Observed response |
| --- | --- |
| `/api/mobile/v1/session` | 401 JSON for each of `passenger`, `operator`, `conductor` |
| `/api/mobile/v1/overview` | 401 JSON for each of `passenger`, `operator`, `conductor` |
| `/api/mobile/v1/notifications` | 401 JSON for each of `passenger`, `operator`, `conductor` |
| `/api/health` | 200, JSON `ready: true` |

Roles are supplied as query parameters, for example `?role=passenger`.
Every native response was exactly `{"ok":false,"message":"Sign in to continue."}`,
with JSON content type, private/no-store caching, `Vary` including `Cookie`,
and `X-Content-Type-Options: nosniff`. No credentials, cookies, login/SMS
requests or mutations were sent during verification. The earlier 404 results
are superseded. This verifies the native API boundary and database health;
authenticated sign-in and complete business flows still need integration checks.

The approved origin is now verified for `TWENDE_IOS_API_ORIGIN`. Richard's next
step is to add that repository **Actions variable** with the exact origin below.
No signed IPA, native screenshot capture or Apple upload is claimed by this
deployment. The Cloudflare job has no Apple credentials or upload steps.

## Exact GitHub Actions secret names

The workflow `.github/workflows/twende-cloudflare-native-api.yml`, named
**Twende Cloudflare native API**, reads these two repository Actions secrets:

```text
CLOUDFLARE_API_TOKEN
CLOUDFLARE_ACCOUNT_ID
```

Store the values privately in GitHub under **Settings → Secrets and variables →
Actions → Repository secrets**. Do not paste them into chat or commit them.
The four existing `TWENDE_IOS_` Apple signing secrets remain separate and are
not exposed to this Cloudflare job.

Use an API token scoped to the Cloudflare account containing the existing
Worker. Current Cloudflare documentation supports Workers **Editor** access
scoped to this Worker; the official CI guide also documents the **Edit
Cloudflare Workers** token template, with account/resource scope narrowed to
the deployment target. The workflow needs to read the account's workers.dev
subdomain and this Worker's settings/deployments as well as deploy it. If a
narrow token denies one of those reads, the job stops before deployment; review
that exact permission instead of granting unrelated account administration.
No Cloudflare Global API Key is needed. Existing database and SMS secrets stay
on the Worker.

## What the workflow does

1. Checks out the exact GitHub event SHA and verifies that the recorded release
   and native foundation remain its ancestors. It checks both current release
   branch heads and stops if the recovered release baseline has advanced.
2. Runs the deployment/API safeguards and checks the two credential names
   without reading their values into the configuration check.
3. Installs lockfile dependencies with Node.js 22, tests native request
   validation and builds the full Next.js/OpenNext Cloudflare bundle.
4. Reads the exact existing Worker's account subdomain, current deployment,
   runtime settings and binding metadata. It rejects an incorrect target,
   unsupported settings/bindings, or a split deployment needing separate review.
5. Creates a private temporary deployment config containing the new native flag
   and supported live settings/bindings. Existing plaintext variable values
   are omitted from that config and preserved with `--keep-vars`; existing
   secrets remain remote. In particular, the tracked historical values
   `TWENDE_ENV=demo` and `PAYMENT_PROVIDER=simulated` are not blindly reapplied.
   The job does not switch the live environment or payment mode.
6. Rechecks the baseline immediately before deploying, then invokes the
   repository-pinned OpenNext CLI with the prepared config and a version tag
   containing the exact source SHA. Wrangler may print private configuration
   diffs, so raw deployment output goes to a private temporary log that is
   neither echoed nor uploaded.
7. Reads back the actual deployment/version tag and checks the new flag and
   preserved settings. It then makes the four public HTTPS readiness probes.
8. Saves only a public deployment report after all checks pass. Private state,
   generated config and raw logs are removed even when the job fails.

The pre-deployment state check is not an atomic lock against a separate person
deploying from the Cloudflare dashboard at exactly the same time. Avoid a
simultaneous manual deployment while this job runs. GitHub serializes this
workflow's own deployment jobs.

The workflow does not migrate/reset a database, replace runtime credentials,
sign an iOS app, upload to Apple, or set Richard's GitHub iOS API-origin variable.

## Expected public verification

With the native flag enabled, these valid-role unauthenticated GETs must return
401 JSON:

```json
{"ok":false,"message":"Sign in to continue."}
```

The required response headers include `Cache-Control: private, no-store`,
`Vary: Cookie` and `X-Content-Type-Options: nosniff`. The separate `/api/health`
probe must return 200 JSON with `ready: true`.

Without the `role` parameter, the native handlers return 400 for the missing
role. The automated readiness check deliberately sends a valid role and
expects 401. No test sends a PIN,
SMS request, authenticated cookie or mutation to the public server.

Passing these checks proves the enabled native API boundary and existing
database health probe. It does not prove successful authenticated sign-in,
operator SMS, complete native feature parity, APNs delivery or Apple acceptance.

## Resume and then build iOS

If the job stops for missing Cloudflare credentials, add only the exact two
names above. Then rerun that latest failed Cloudflare job, after confirming its
source is still the intended branch head. GitHub reruns use the original run's
commit; do not rerun a stale job after newer source has been introduced.

Only after the live API checks pass, Richard will set this **repository
variable** (Actions → Variables):

```text
TWENDE_IOS_API_ORIGIN
```

to this exact value:

```text
https://twende-fleet-refresh.richardkalambata495.workers.dev
```

There is no path or trailing slash. Publish the exact current source SHA before
running the signed iOS workflow. Both requested iOS versions remain `1.0.0`,
build `1`; actual metadata and certificate fingerprints must come from the
exported and verified IPAs.

Next capture actual latest native-build screenshots with approved accounts and
non-sensitive data. Simulator captures must identify the Simulator companion
build and its exact source/version separately from the distribution IPA.
**No App Store Connect or TestFlight upload is authorized until Richard has
seen the complete actual screenshot set and explicitly approved it.**

## Primary references

- [Cloudflare GitHub Actions authentication](https://developers.cloudflare.com/workers/ci-cd/external-cicd/github-actions/)
- [Cloudflare Workers roles and permissions](https://developers.cloudflare.com/workers/authorization/workers/)
- [Wrangler deployment options](https://developers.cloudflare.com/workers/wrangler/commands/workers/)
- [OpenNext runtime variables and keep-vars](https://opennext.js.org/cloudflare/howtos/env-vars)
