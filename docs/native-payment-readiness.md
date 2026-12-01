# Native payments and Fleet readiness

## Audit scope

This is a source audit of commit
`6c1a473c6deb0522c5e15a85d51630a01bea50b5` on
`ios/2026-11-28-native-app`, performed on December 1, 2026. It describes the
existing payment services that the native business API must use or protect.
It does not claim that an authenticated live payment, assignment or ticket
verification has been performed.

The only approved production origin is:

```text
https://twende-fleet-refresh.richardkalambata495.workers.dev
```

Both Twende Rider and Twende Fleet use that origin. A successful health probe,
native route response, iOS archive or signing check does not establish that a
payment provider can collect or settle real money.

## What exists and what is missing

| Operation | Existing implementation | Readiness for real money / operations |
| --- | --- | --- |
| Rider wallet top-up | `lib/service.ts::topUp` calls the selected provider and writes a wallet credit. | The only provider is simulated. Production deliberately rejects this operation. |
| Fare payment from wallet | `lib/service.ts::payFare` atomically debits the internal wallet and creates a pending ride/code, with an idempotency key. | Production deliberately rejects this operation. A wallet balance is not proof of external funding. |
| Provider confirmation journal | `lib/payments/collections.ts` and `migrations/003_collection_ledger.sql` provide matched, deduplicated, append-only collection confirmations. | No live adapter or webhook calls this code, and confirmed postings do not fund the spendable wallet. |
| Operator bus assignment | `lib/service.ts::assignConductor` checks fleet ownership and updates real assignments in a transaction. | It can operate independently of a payment provider when invoked through authenticated, role-scoped native endpoints. |
| Conductor shifts | `lib/tracking.ts` provides the existing assignment/shift services. | These are operational records, not payment confirmations. Their authorization and assignment checks must remain intact. |
| Conductor fare-code verification | `lib/service.ts::verifyCode` checks the active shift, matching bus/fleet, expiry and one-time status. | It does not prove that the original fare was funded by a real collection. It must not be exposed as verified real payment without that proof. |
| Operator withdrawal | `lib/service.ts::requestPayout` reserves/checks internal earnings and uses the simulated provider. | Production deliberately rejects it. There is no real disbursement adapter. |
| Conductor payout record | `lib/service.ts::recordConductorPayout` records an operator-entered transfer reference and destination. | It records a claimed external transfer; it does not execute or independently verify a transfer. Production deliberately rejects it. |

### The provider is a simulation, not a missing API key

[`lib/payments/index.ts`](../lib/payments/index.ts) rejects all provider selection
in `TWENDE_ENV=production`. Outside production, the only supported
`PAYMENT_PROVIDER` value is `simulated`; any other value throws an error.
[`SimulatedPaymentProvider`](../lib/payments/simulated.ts) returns success
locally. Its top-up reference starts with `SIM-`; neither top-up nor payout
calls a bank or mobile-money API.

Changing an environment flag, replacing a disabled button, or choosing a
different provider string cannot make this integration live. The production
guards in `payFare`, `cancelFare`, `topUp`, `recordConductorPayout`, and
`requestPayout` must not be removed to make a screenshot appear successful.
Native payment endpoints must reject simulation even if the existing Worker's
runtime environment happens to permit the historical demo services.

### The collection journal is not yet a spendable wallet

[`recordVerifiedCollection`](../lib/payments/collections.ts) is explicitly an
internal function. Its caller must authenticate the provider's confirmation
before calling it. The function matches the collection, provider, merchant,
transaction, amount and currency, and deduplicates provider events and
transactions. It does not authenticate a network callback itself.

The journal writes `payment_collection_postings` and
`payment_collection_confirmations`. Meanwhile `getBalance` sums
`wallet_transactions.amount_ngwee`. There is no connection that credits the
wallet exactly once after a trusted collection, and no external webhook route
in this audited source. This integration and the correct production migration
state must be established before a journal confirmation can fund a fare.

The normal native Cloudflare deployment deliberately does not migrate the
database. Do not infer that migration 003 is applied to production merely
because the file exists in the repository.

### Existing ticket codes have no trusted funding provenance

`verifyCode` protects against the wrong fleet, wrong bus, inactive/expired
shift, expired ticket and repeat use. However, it does not check a verified
provider collection or a trusted live-funding relationship. The current ride
record has no such relationship. Historical credits, demo seed credits and
simulated top-ups share the wallet ledger; a non-demo user can also have
simulated credit. The top-up ledger's `provider` field contains a network name,
so a value such as `mtn` is not proof of an actual MTN collection.

Changing a pending ride to `verified` makes it count toward the operator's
earned amount. Therefore native verification must fail closed for tickets
without explicit, trusted real-funding provenance. `user.demo=false`, a
positive balance, a valid four-character code, a network name, or a production
flag is insufficient evidence. Existing rows must not silently become real
paid tickets when a new adapter is enabled.

Until that funding path exists, the native API and UI must state that paid
ticket verification is unavailable, separately from real assignment and shift
operations. No demo-funded ticket should be created or verified on the official
host to obtain a success screenshot.

## Native boundary changes accompanying this audit

The new [`lib/mobile/business.ts`](../lib/mobile/business.ts) handlers bind
requests to the authenticated role and existing services:

- Assignment lookup and update use the operator session's ID, never a caller's
  supplied operator identity. The existing transactional service remains
  responsible for ownership and conflicting-assignment checks.
- Fare lookup and journey history use the authenticated rider. Historical
  receipts explicitly return `fundingVerified: false`.
- Fare-payment and paid-ticket-verification requests authenticate the Rider or
  conductor role respectively, then return HTTP 503 with
  `LIVE_PAYMENTS_NOT_CONFIGURED`. They have no dependency on the historical
  `payFare`, `topUp`, or `verifyCode` functions.
- [`nativePaymentCapability`](../lib/mobile/payment-capability.ts) is
  unconditionally unavailable. Demo-mode runtime settings cannot activate a
  simulated payment path. The Overview response shares that same capability.

These changes make actual bus-assignment services accessible to native clients
and report the payment blocker accurately. They do not implement the missing
external collection, wallet funding or payout integration described below.

## Work needed to enable real payments

1. Select and onboard the actual Zambia payment partner and establish the
   production merchant account. Confirm which collection and disbursement
   products, mobile networks and ZMW settlement the account can use.
2. Implement that partner's live adapter using its actual documented API,
   request idempotency and status model. An accepted or pending request must
   not be reported as a completed charge.
3. Implement the authenticated provider callback and/or trusted status query.
   Match merchant, collection, transaction, amount and currency; reject forged
   or mismatched confirmations; handle retries and duplicate events.
4. Connect a verified collection to spendable wallet credit exactly once,
   transactionally. Preserve append-only accounting and distinguish real funds
   from legacy simulation. Define and implement refund/reversal behavior.
5. Associate fare debits and issued tickets with trusted real funding. Keep the
   existing fare, ownership, expiry, shift, retry and one-time verification
   checks. Prevent legacy simulated balances and tickets from crossing this
   boundary.
6. Implement actual operator settlement/disbursement, its verified destination,
   pending/succeeded/failed status handling and reconciliation. An operator's
   manually entered transfer reference must not be treated as independently
   confirmed settlement. Apply Richard's agreed settlement rules when wiring
   the selected provider.
7. Exercise the integration against the provider's test environment and an
   isolated application database, then verify the approved production setup
   through a controlled transaction and reconciliation. Only after those checks
   should native payment capabilities become available.

### Inputs needed from Richard

These are setup inputs, not requests to paste secrets into chat:

- Selected payment provider/aggregator and its official API documentation.
- Approved production merchant/account identifier and enabled collection and
  payout products.
- Provider test account and production credential setup through the approved
  server-side secret store.
- Provider callback authentication method and allowed callback configuration.
- Verified merchant settlement destination and the existing agreed payout rules.
- Approved accounts and permission for a controlled real transaction when the
  implementation and provider onboarding are ready.

The repository does **not** yet define partner-specific live-payment secret
names, because no live adapter exists. Those exact names must follow the chosen
adapter; adding invented names now would not enable a provider.

### Existing configuration names

The relevant existing names are listed without values. Their presence here is
not a claim that a value is missing from the deployed Worker.

| Purpose | Existing names |
| --- | --- |
| Application and provider mode | `TWENDE_ENV`, `PAYMENT_PROVIDER` |
| Native API availability | `TWENDE_NATIVE_API_ENABLED` |
| Application database | `DATABASE_URL`, `DATABASE_URL_UNPOOLED`, `TWENDE_MANAGED_DATABASE`, `TWENDE_WORKERS` |
| Separate migration credential | `TWENDE_MIGRATION_DATABASE_URL` |
| Operator SMS policy | `OPERATOR_SMS_REQUIRED` |
| Operator SMS service | `TWILIO_VERIFY_SERVICE_SID`, `TWILIO_API_KEY`, `TWILIO_API_SECRET` |
| PIN reset SMS service | `TWILIO_PIN_RESET_SERVICE_SID` |
| Cloudflare deployment | `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` |

The deployment workflow preserves the existing live settings with `--keep-vars`.
Historical `TWENDE_ENV=demo` and `PAYMENT_PROVIDER=simulated` entries in the
tracked Wrangler configuration do not establish the live runtime values.
`/api/health` does not disclose or prove those values.

## Approved accounts for authenticated screenshots

| Role | Required real account/data |
| --- | --- |
| Rider (`passenger`) | Existing approved non-demo account, registered phone and six-digit PIN, with non-sensitive current data. An empty wallet is acceptable; do not seed pretend money for screenshots. |
| Operator | Existing approved operator account, registered phone and six-digit PIN, ownership of the approved buses/conductors, and access to receive and complete the normal SMS verification when required. |
| Conductor | Existing approved conductor account belonging to that operator, registered phone and six-digit PIN, and an approved bus assignment/current shift for the screens to be captured. |

`requiresOperatorSms()` requires SMS when `TWENDE_ENV=production` or
`OPERATOR_SMS_REQUIRED=1`. The existing login flow uses a six-digit SMS challenge
with a five-minute expiry. Preserve this verification; no operator SMS bypass
is part of screenshot capture. Credentials and one-time codes must not be
committed or published in screenshots or artifacts.

A paid-ticket success screenshot additionally needs an actually funded,
unexpired ticket for the conductor's assigned bus and active shift, after the
live provider integration above is complete. It cannot be produced honestly
from the existing simulated provider.

## Verification boundaries

Independent local validation on December 1 passed:

- `node --test tests/mobile-api-request.test.mjs`: 7 tests.
- `node --import tsx --test tests/mobile-business.test.ts`: 16 tests.

The business suite checks fixed-role authentication, missing/wrong-role
sessions, caller identity injection, origin/body boundaries, session-scoped
assignment calls, service ownership rejection, receipt ownership, legacy
receipt funding labels, and rejection of native payment/paid-ticket success
across production and demo-mode settings. It uses isolated service doubles;
it does not claim to execute the production database transaction or Twilio.
The existing assignment transaction and paid-ticket code were also reviewed
directly in source. No production request, assignment or payment was made by
these tests.

Database integration tests must additionally establish real cross-fleet
assignment denial, transaction retries and overlapping-shift behavior in an
isolated database. Tests must not mutate production or create fake funding there.

Authenticated role flows, provider collection, payout settlement and real
funding provenance require additional evidence; a 401 readiness probe and a
signed IPA do not prove them. Richard must still see and approve both apps'
actual latest-build screenshot sets before any App Store Connect or TestFlight
upload.
