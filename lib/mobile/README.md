# Native mobile API v1

The official API origin is
`https://twende-fleet-refresh.richardkalambata495.workers.dev`.
Source changes become available there only after the reviewed Cloudflare
deployment and live route checks pass. A route file in the branch is not proof
of deployment. Native clients must use this exact HTTPS origin, without a path.

The API is **disabled by default**. Every handler returns a safe 503 before
reading credentials or querying a database unless the server environment has
`TWENDE_NATIVE_API_ENABLED=1`. The Cloudflare native deployment workflow enables
this explicitly. A normal preview deployment does not expose the API
automatically.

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
  paymentMode: 'unavailable';
  payment: PaymentCapability;
};
```

Rider data is scoped to the authenticated rider. Conductor bus data is limited
to the conductor's assignment. Operator bus data comes from the existing
owner-scoped service, and is reduced to the fields above. No raw database rows
are included. See `lib/types.ts` for `PublicUser`, `RideCard`, and `Notice`.

`paymentMode` remains for older clients. `payment` is the authoritative native
capability, and is deliberately unavailable in every environment:

```typescript
type PaymentCapability = {
  mode: 'unavailable';
  available: false;
  canVerifyTickets: false;
  liveProviderReady: false;
  reasonCode: 'LIVE_PAYMENTS_NOT_CONFIGURED';
  message: string;
};
```

There is no live collection adapter, authenticated provider callback that credits
the spendable wallet, per-fare trusted funding proof, or real payout settlement
in this source. The existing provider is simulated. Neither `TWENDE_ENV` nor an
arbitrary `PAYMENT_PROVIDER` value establishes that live money works. The native
routes never fall back to simulated debits or legacy paid-ticket verification.
See `docs/native-payment-readiness.md` for the remaining production dependencies.
Signup, payout and account-deletion operations are not added by these routes.

## Rider fare details and journey records

All `/fares` requests authenticate the `passenger` session. A caller cannot
choose another rider or role.

`GET /fares?fleetNumber=12` returns an active bus accepting Twende fare records,
its configured fare options, the signed-in rider's recorded wallet balance, and
the payment capability:

```typescript
{
  ok: true,
  bus: { fleetNumber, route, status, defaultFareNgwee, fareNgwee: number[] },
  balanceNgwee: number,
  payment: PaymentCapability
}
```

Fleet numbers are one to four digits; leading zeros are preserved. Bus lookup
and a displayed balance do not establish that live fare payment is available.

`GET /fares?rideId=...` returns an existing, rider-owned journey record:
`{ ok: true, receipt: { ...Receipt, fundingVerified: false }, payment }`.
The receipt fields are `id`, `code`, `fleetNumber`, `route`, `amountNgwee`,
`status`, `createdAt`, `verifiedAt`, and `balanceNgwee`. Timestamps are Unix
milliseconds. A legacy `status: 'verified'` is a recorded database state; it is
not evidence of trusted live funding. Native clients must not present such a
record or code as a valid live-paid boarding ticket.

`GET /fares?requestId=...` looks up the same rider-specific deterministic ride
ID used by the existing idempotent fare service. It does not submit a payment.
Both receipt lookups return 404 with `code: 'RECEIPT_NOT_FOUND'` for unavailable
or foreign records. A 404 is not proof that an earlier request with an uncertain
network outcome cannot still commit. Clients must retain the original request
ID when recovering an uncertain intent. Exactly one query selector is allowed;
duplicate selectors and caller-selected actor IDs are rejected.

`POST /fares` accepts this future live-payment contract:

```json
{ "fleetNumber": "12", "fare": "5.00", "requestId": "dc12e967-7147-4df9-aed3-e95bc63fcae4" }
```

After transport, schema and session validation, it currently returns **503**
with `{ ok: false, code: 'LIVE_PAYMENTS_NOT_CONFIGURED', message, payment }`.
It never calls `payFare`, a simulated provider, or a wallet mutation. This is a
definitive rejection before payment submission, including in a demo environment.
Amounts are decimal strings; request IDs must be 12–80 letters, digits, hyphens
or underscores. Unknown body fields are rejected.

## Operator assignments

`GET /assignments` authenticates the `operator` session and returns only that
operator's buses and eligible conductors:

```typescript
{
  ok: true,
  buses: { id, fleetNumber, route, status, conductorId, conductorName }[],
  conductors: { id, shortName, busFleet }[]
}
```

`PATCH /assignments` accepts `{ "busId": "...", "conductorId": "..." }`.
Explicit `"conductorId": null` removes the assignment; omitting it is invalid.
The server always supplies the authenticated operator ID to the existing
transactional assignment service. It checks bus and conductor ownership,
rejects closing conductor accounts, serializes changes for that fleet, updates
the dated and persistent assignment, and ends displaced shifts. Cross-fleet
resources produce a business rejection without changing assignments.
Success returns `{ "ok": true }`; a service rejection returns 422. No phone
numbers or client-selected owner IDs are included in this contract.

The existing operator session lookup continues to enforce the operator SMS
verification policy. The verification challenge cookie alone cannot authorize
an assignment. These are real database assignment operations; they do not
depend on enabling money features.

## Conductor paid-ticket capability

`GET /tickets/verify` authenticates the `conductor` session and returns
`{ ok: true, payment: PaymentCapability }`. It accepts no query parameters and
does not look up or consume a code.

`POST /tickets/verify` accepts `{ "code": "AB2C" }` and currently returns the
same **503** `LIVE_PAYMENTS_NOT_CONFIGURED` response after validation and
authentication. The existing `verifyCode` service can accept legacy/demo-funded
rides and alter operator earned totals. Until a trustworthy live funding path
exists, the native route never calls it. An existing code, non-demo account,
positive wallet balance or environment flag is insufficient evidence of funding.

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

## Validation

`node --test tests/mobile-api-request.test.mjs` validates origin rejection,
request body size/content handling, role/proof injection rejection, notification
input scope, and private-cache headers.

`node --import tsx --test tests/mobile-business.test.ts` validates the new
business transport and service boundaries with controlled dependencies: fixed
session roles, identity/schema/origin rejection, scoped request arguments,
private response headers, idempotency lookup, legacy funding labels, and
unconditional monetary rejection in demo and production configurations. These
tests do not exercise a real database or SMS provider.

`npm test` includes an isolated local-PostgreSQL assignment integration test in
`tests/flows.test.ts`. It exercises the real transaction through the native
handler with only the session lookup replaced, checking cross-fleet rejection,
displaced shift closure and explicit unassignment. Its database guard rejects
nonlocal database URLs. The deployment workflow runs this against its test
PostgreSQL service; no live assignment or payment is used as a test.
