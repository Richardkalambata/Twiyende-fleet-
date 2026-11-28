# Native mobile API v1 — development foundation

These handlers are new, unpublished source. Their presence in this branch does
not mean the public Twende server already provides them. Integration requires a
reviewed backend deployment and tests against a separate test database.

The API is **disabled by default**. Every handler returns a safe 503 before
reading credentials or querying a database unless the server environment has
`TWENDE_NATIVE_API_ENABLED=1`. Enable this only in a deliberately configured
native test environment until integration is complete. A normal preview
deployment does not expose the new API automatically.

The handlers call existing services directly. They never call Next.js Server
Actions by generated action IDs, bypass operator verification, or enable the
disabled production payment paths.

## Transport and sessions

- Base path: `/api/mobile/v1` under the configured, trusted Twende HTTPS origin.
- All responses use `Cache-Control: private, no-store` and JSON.
- POST/PATCH use `Content-Type: application/json` and an `Origin` header exactly
  equal to the API origin (scheme and host, no path or trailing slash).
- DELETE also requires the exact `Origin` header. The native client explicitly
  supplies it. Missing origins and foreign origins are rejected.
- JSON bodies are bounded to 4,096 bytes, counting the actual streamed bytes.
- Role selectors are `passenger`, `conductor`, or `operator`; no owner/business
  aliases are accepted at this boundary.
- Existing authenticated role cookies remain the credentials:
  `twende_rider_session`, `twende_conductor_session`,
  `twende_operator_session`. The operator SMS challenge uses
  `twende_operator_verification`.
- Keep allowed cookies in Keychain, honor deletion/expiration, and attach them
  only to the configured HTTPS origin. Disable redirect credential forwarding
  and the default shared cookie jar. Do not store PINs or SMS codes.
- Responses never return session token values or PIN hashes in JSON. Cookies
  are set through existing `lib/auth.ts` and operator-verification services.
- General error shape is `{ "ok": false, "message": "..." }`. Internal
  exceptions produce a generic 500 response with no SQL, stack, or secret data.

## Session

`POST /session`:

```json
{ "role": "passenger", "phone": "+260970000000", "pin": "123456" }
```

This example is a schema example, not a reviewer account. Successful sign-in
returns `{ "ok": true, "user": PublicUser }` and a role session cookie.

When the server requires operator verification, operator PIN sign-in returns
`{ "ok": true, "step": "sms" }` and an operator-verification challenge cookie.
Complete it by retaining that cookie and sending:

```json
{ "role": "operator", "code": "123456" }
```

The existing five-minute challenge, five-attempt bound, SMS send rate limit,
Twilio approval, unchanged-PIN proof, and session creation checks all remain in
force. The client cannot set `operatorVerified` or request a PIN-only production
operator session. The challenge cookie alone is not an authenticated session.

`GET /session?role=passenger` returns the authenticated user or 401.

`DELETE /session?role=passenger` revokes that role's session and expires its
cookie. For a conductor, the existing shift is ended before session revocation.
The successful response is `{ "ok": true }`.

## Overview

`GET /overview?role=passenger`:

```typescript
type Overview = {
  ok: true;
  user: PublicUser; // lib/types.ts; no PIN hash
  balanceNgwee?: number; // rider only
  todayRides?: number; // conductor only
  todayNgwee?: number; // conductor only
  buses: { id: string; fleetNumber: string; route: string | null }[];
  rides: RideCard[]; // recent rider records; empty for the other roles
  notices: Notice[];
  paymentMode: 'simulated' | 'unavailable';
};
```

Rider data is scoped to the authenticated rider. Conductor bus data is limited
to the conductor's assignment. Operator bus data comes from the existing
owner-scoped service, and is reduced to the fields above. No raw database rows
are included. See `lib/types.ts` for `PublicUser`, `RideCard`, and `Notice`.

`paymentMode` reports the existing backend policy; it is not an enable switch.
There is no configured live payment adapter in this source. These new handlers
do not add payment, payout, signup, or account-deletion operations.

## Notifications

`GET /notifications?role=passenger` returns
`{ "ok": true, "notices": Notice[] }`.

`PATCH /notifications` with `{ "role": "passenger", "id": "ntf_example" }`
marks a notice read through the existing user-scoped service. It returns
`{ "ok": true }`; a foreign/nonexistent ID changes no row and does not reveal
whether a different user's notice exists.

These are stored in-app notices. **They do not deliver APNs push notifications.**
APNs still requires device-token registration/storage with logout cleanup,
separate app topics and environment handling, backend event delivery/retries,
invalid-token cleanup, Apple push capability/profiles, and a protected provider
credential on the server. No fake successful APNs registration endpoint exists.

## Validation performed locally

`node --test tests/mobile-api-request.test.mjs` validates origin rejection,
request body size/content handling, role/proof injection rejection, notification
input scope, and private-cache headers. It does not exercise a database or SMS
provider. Full route integration, deployment, and native device tests remain.
