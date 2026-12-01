import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { afterEach, beforeEach, test } from 'node:test';
import { createMobileBusinessHandlers } from '../lib/mobile/business';
import type { PublicUser, Receipt, Role } from '../lib/types';

const ORIGIN = 'https://twende.example.test';
const REQUEST_ID = 'dc12e967-7147-4df9-aed3-e95bc63fcae4';
type Dependencies = Parameters<typeof createMobileBusinessHandlers>[0];
type Call = { name: string; args: unknown[] };
const environment = {
  enabled: process.env.TWENDE_NATIVE_API_ENABLED,
  mode: process.env.TWENDE_ENV,
  provider: process.env.PAYMENT_PROVIDER,
};

beforeEach(() => { process.env.TWENDE_NATIVE_API_ENABLED = '1'; });
afterEach(() => {
  for (const [key, value] of [
    ['TWENDE_NATIVE_API_ENABLED', environment.enabled],
    ['TWENDE_ENV', environment.mode],
    ['PAYMENT_PROVIDER', environment.provider],
  ] as const) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
});

function user(role: Role): PublicUser {
  return {
    id: `${role}_signed_in`, name: 'Test account', shortName: 'Test',
    phone: '+260970000000', role, initials: 'TA', demo: false,
    payoutPhone: null, payoutNetwork: null,
  };
}

const receipt: Receipt = {
  id: 'ride_own', code: 'AB2C', fleetNumber: '0015', route: 'Test route',
  amountNgwee: 500, status: 'verified', createdAt: 1_796_000_000_000,
  verifiedAt: 1_796_000_010_000, balanceNgwee: 4500,
};

function harness(overrides: Partial<Dependencies> = {}) {
  const calls: Call[] = [];
  const record = (name: string, args: unknown[]) => calls.push({ name, args });
  const dependencies: Dependencies = {
    async getCurrentUser(role) { record('auth', [role]); return user(role); },
    async getFareBusOption(fleet) {
      record('bus', [fleet]);
      return { fleetNumber: fleet, route: 'Test route', status: 'active', defaultFareNgwee: 500, fareNgwee: [500, 750] };
    },
    async getBalance(id) { record('balance', [id]); return 4500; },
    async getReceipt(id, rideId) { record('receipt', [id, rideId]); return { ...receipt, id: rideId }; },
    async listOwnerBuses(id) {
      record('buses', [id]);
      return [{ id: 'bus_own', fleetNumber: '0015', route: 'Test route', status: 'active',
        conductorId: 'conductor_own', conductorName: 'Test conductor', conductorInitials: 'TC',
        plate: 'TEST', rides: 0, earningsNgwee: 0 }];
    },
    async listConductors(id) {
      record('conductors', [id]);
      return [{ id: 'conductor_own', shortName: 'Test conductor', phone: '+260970000001', busFleet: '0015', closesAt: null }];
    },
    async assignConductor(ownerId, busId, conductorId) { record('assign', [ownerId, busId, conductorId]); return { ok: true }; },
    ...overrides,
  };
  // These traps are intentionally outside the supported dependency contract.
  // Native monetary calls must never reach demo-era service methods.
  const forbiddenServices = {
    async payFare() { assert.fail('Native handler attempted payFare without live funding.'); },
    async verifyCode() { assert.fail('Native handler attempted to verify an unproven paid ticket.'); },
  };
  return { calls, handlers: createMobileBusinessHandlers({ ...dependencies, ...forbiddenServices }) };
}

function read(path: string) { return new Request(`${ORIGIN}/api/mobile/v1/${path}`); }
function write(path: string, body: unknown, method = 'POST', origin = ORIGIN, contentType = 'application/json') {
  return new Request(`${ORIGIN}/api/mobile/v1/${path}`, {
    method, body: JSON.stringify(body), headers: { origin, 'content-type': contentType },
  });
}
const fareBody = { fleetNumber: '0015', fare: '5.00', requestId: REQUEST_ID };

async function responseJSON(response: Response, status: number) {
  assert.equal(response.status, status);
  assert.equal(response.headers.get('cache-control'), 'private, no-store');
  assert.equal(response.headers.get('vary'), 'Cookie');
  assert.equal(response.headers.get('x-content-type-options'), 'nosniff');
  return response.json();
}

test('disabled native API stops every business route before authentication or services', async () => {
  delete process.env.TWENDE_NATIVE_API_ENABLED;
  const { calls, handlers } = harness();
  for (const response of [
    await handlers.faresGET(read('fares?fleetNumber=15')),
    await handlers.faresPOST(write('fares', fareBody)),
    await handlers.assignmentsGET(read('assignments')),
    await handlers.assignmentsPATCH(write('assignments', { busId: 'bus_own', conductorId: null }, 'PATCH')),
    await handlers.ticketsGET(read('tickets/verify')),
    await handlers.ticketsPOST(write('tickets/verify', { code: 'AB2C' })),
  ]) await responseJSON(response, 503);
  assert.deepEqual(calls, []);
});

test('every route selects its fixed authenticated role and rejects absent sessions', async () => {
  const roles: Role[] = [];
  const { calls, handlers } = harness({ async getCurrentUser(role) { roles.push(role); return null; } });
  for (const response of [
    await handlers.faresGET(read('fares?fleetNumber=15')),
    await handlers.faresPOST(write('fares', fareBody)),
    await handlers.assignmentsGET(read('assignments')),
    await handlers.assignmentsPATCH(write('assignments', { busId: 'bus_own', conductorId: null }, 'PATCH')),
    await handlers.ticketsGET(read('tickets/verify')),
    await handlers.ticketsPOST(write('tickets/verify', { code: 'AB2C' })),
  ]) await responseJSON(response, 401);
  assert.deepEqual(roles, ['passenger', 'passenger', 'operator', 'operator', 'conductor', 'conductor']);
  assert.deepEqual(calls, []);
});

test('a mismatched returned session role cannot read a fleet or mutate assignments', async () => {
  const { calls, handlers } = harness({ async getCurrentUser() { return user('passenger'); } });
  await responseJSON(await handlers.assignmentsGET(read('assignments')), 401);
  await responseJSON(await handlers.assignmentsPATCH(write('assignments', { busId: 'bus_own', conductorId: 'conductor_own' }, 'PATCH')), 401);
  await responseJSON(await handlers.ticketsPOST(write('tickets/verify', { code: 'AB2C' })), 401);
  assert.deepEqual(calls, []);
});

test('every mutation enforces exact origin and JSON content type before service access', async () => {
  const { calls, handlers } = harness();
  const mutations = [
    { fn: handlers.faresPOST, path: 'fares', body: fareBody, method: 'POST' },
    { fn: handlers.assignmentsPATCH, path: 'assignments', body: { busId: 'bus_own', conductorId: null }, method: 'PATCH' },
    { fn: handlers.ticketsPOST, path: 'tickets/verify', body: { code: 'AB2C' }, method: 'POST' },
  ];
  for (const mutation of mutations) {
    await responseJSON(await mutation.fn(write(mutation.path, mutation.body, mutation.method, 'https://foreign.example.test')), 403);
    await responseJSON(await mutation.fn(write(mutation.path, mutation.body, mutation.method, `${ORIGIN}/`)), 403);
    await responseJSON(await mutation.fn(write(mutation.path, mutation.body, mutation.method, ORIGIN, 'text/plain')), 415);
    await responseJSON(await mutation.fn(write(mutation.path, { note: 'é'.repeat(3000) }, mutation.method)), 413);
  }
  assert.deepEqual(calls, []);
});

test('assignment schema rejects identity injection, omitted unassign choice, and malformed identifiers', async () => {
  const { calls, handlers } = harness();
  for (const body of [
    { busId: 'bus_own', conductorId: 'conductor_own', ownerId: 'operator_foreign' },
    { busId: 'bus_own', conductorId: 'conductor_own', role: 'operator' },
    { busId: 'bus_own' },
    { busId: 'bus_own', conductorId: '' },
    { busId: '../bus_foreign', conductorId: null },
    { busId: 'bus_own', conductorId: 1 },
    { busId: 'x'.repeat(101), conductorId: null },
  ]) await responseJSON(await handlers.assignmentsPATCH(write('assignments', body, 'PATCH')), 400);
  assert.deepEqual(calls, []);
});

test('assignment listing is scoped to the session operator and strips unnecessary personal fields', async () => {
  const { calls, handlers } = harness();
  const body = await responseJSON(await handlers.assignmentsGET(read('assignments')), 200);
  assert.deepEqual(calls, [
    { name: 'auth', args: ['operator'] },
    { name: 'buses', args: ['operator_signed_in'] },
    { name: 'conductors', args: ['operator_signed_in'] },
  ]);
  assert.deepEqual(body, {
    ok: true,
    buses: [{ id: 'bus_own', fleetNumber: '0015', route: 'Test route', status: 'active', conductorId: 'conductor_own', conductorName: 'Test conductor' }],
    conductors: [{ id: 'conductor_own', shortName: 'Test conductor', busFleet: '0015' }],
  });
});

test('assignment changes pass only the authenticated operator and explicit conductor choice to the service', async () => {
  const { calls, handlers } = harness();
  for (const conductorId of ['conductor_own', null]) {
    assert.deepEqual(await responseJSON(await handlers.assignmentsPATCH(write('assignments', { busId: 'bus_own', conductorId }, 'PATCH')), 200), { ok: true });
  }
  assert.deepEqual(calls.filter((call) => call.name === 'assign'), [
    { name: 'assign', args: ['operator_signed_in', 'bus_own', 'conductor_own'] },
    { name: 'assign', args: ['operator_signed_in', 'bus_own', null] },
  ]);
});

test('service ownership rejection remains a rejection and internal database errors are not exposed', async () => {
  const rejected = harness({ async assignConductor() { return { ok: false, message: 'Choose one of your buses.' }; } });
  const failure = await responseJSON(await rejected.handlers.assignmentsPATCH(write('assignments', { busId: 'bus_foreign', conductorId: null }, 'PATCH')), 422);
  assert.deepEqual(failure, { ok: false, message: 'Choose one of your buses.' });
  const broken = harness({ async assignConductor() { throw new Error('postgres://private:password@database.example/secrets'); } });
  const internal = await responseJSON(await broken.handlers.assignmentsPATCH(write('assignments', { busId: 'bus_own', conductorId: null }, 'PATCH')), 500);
  assert.equal(JSON.stringify(internal).includes('password'), false);
  assert.match(internal.message, /Refresh your fleet/);
});

test('fare lookup preserves leading-zero fleet IDs and returns only the session rider balance', async () => {
  const { calls, handlers } = harness();
  for (const fleetNumber of ['0', '01', '0015', '12']) {
    const body = await responseJSON(await handlers.faresGET(read(`fares?fleetNumber=${fleetNumber}`)), 200);
    assert.equal(body.bus.fleetNumber, fleetNumber);
    assert.equal(body.balanceNgwee, 4500);
    assert.equal(body.payment.available, false);
    assert.equal(body.payment.liveProviderReady, false);
  }
  assert.equal(calls.filter((call) => call.name === 'balance').every((call) => call.args[0] === 'passenger_signed_in'), true);
});

test('business GET queries reject caller-selected identities, duplicate selectors, and unexpected values', async () => {
  const { calls, handlers } = harness();
  for (const path of [
    'fares', 'fares?fleetNumber=15&rideId=ride_own', 'fares?fleetNumber=15&fleetNumber=21',
    'fares?fleetNumber=15&userId=passenger_foreign', 'fares?fleetNumber=12345',
    'fares?rideId=../foreign', 'fares?requestId=short',
  ]) await responseJSON(await handlers.faresGET(read(path)), 400);
  await responseJSON(await handlers.assignmentsGET(read('assignments?ownerId=operator_foreign')), 400);
  await responseJSON(await handlers.ticketsGET(read('tickets/verify?code=AB2C')), 400);
  assert.equal(calls.every((call) => call.name === 'auth'), true);
});

test('receipt lookup is always scoped to the rider and legacy verified state is never marked live funded', async () => {
  const { calls, handlers } = harness();
  const body = await responseJSON(await handlers.faresGET(read('fares?rideId=ride_own')), 200);
  assert.deepEqual(calls, [
    { name: 'auth', args: ['passenger'] }, { name: 'receipt', args: ['passenger_signed_in', 'ride_own'] },
  ]);
  assert.equal(body.receipt.status, 'verified');
  assert.equal(body.receipt.fundingVerified, false);
  assert.equal(body.payment.canVerifyTickets, false);
});

test('request recovery derives the original passenger-specific idempotent ride ID without submitting payment', async () => {
  const { calls, handlers } = harness();
  const expected = `ride_${createHash('sha256').update(JSON.stringify(['passenger_signed_in', REQUEST_ID])).digest('hex')}`;
  const body = await responseJSON(await handlers.faresGET(read(`fares?requestId=${REQUEST_ID}`)), 200);
  assert.equal(body.receipt.id, expected);
  assert.deepEqual(calls, [
    { name: 'auth', args: ['passenger'] }, { name: 'receipt', args: ['passenger_signed_in', expected] },
  ]);
});

test('absent and foreign receipts have one nonrevealing response', async () => {
  const { handlers } = harness({ async getReceipt() { return null; } });
  const body = await responseJSON(await handlers.faresGET(read('fares?rideId=ride_foreign')), 404);
  assert.deepEqual(body, { ok: false, code: 'RECEIPT_NOT_FOUND', message: 'That journey record could not be found.' });
});

test('fare and ticket write schemas reject actor overrides and invalid values before any service access', async () => {
  const { calls, handlers } = harness();
  for (const body of [
    { ...fareBody, passengerId: 'passenger_foreign' },
    { ...fareBody, fare: 5 }, { ...fareBody, fare: '0' }, { ...fareBody, fare: '-5' },
    { ...fareBody, requestId: 'short' }, { ...fareBody, fleetNumber: '12345' },
  ]) await responseJSON(await handlers.faresPOST(write('fares', body)), 400);
  for (const body of [
    { code: 'AB2C', conductorId: 'conductor_foreign' },
    { code: 'AB2C', role: 'operator' }, { code: 'A' }, { code: 1234 }, { code: ' A2C' },
  ]) await responseJSON(await handlers.ticketsPOST(write('tickets/verify', body)), 400);
  assert.deepEqual(calls, []);
});

test('native fare and paid-ticket operations fail closed in demo, production and arbitrary provider settings', async () => {
  for (const mode of ['demo', 'production', '']) {
    process.env.TWENDE_ENV = mode;
    for (const provider of ['simulated', 'live', 'unconfigured']) {
      process.env.PAYMENT_PROVIDER = provider;
      const { calls, handlers } = harness();
      for (const response of [
        await handlers.faresPOST(write('fares', fareBody)),
        await handlers.ticketsPOST(write('tickets/verify', { code: 'AB2C' })),
      ]) {
        const body = await responseJSON(response, 503);
        assert.equal(body.code, 'LIVE_PAYMENTS_NOT_CONFIGURED');
        assert.equal(body.payment.mode, 'unavailable');
        assert.equal(body.payment.available, false);
        assert.equal(body.payment.canVerifyTickets, false);
        assert.equal(body.payment.liveProviderReady, false);
      }
      assert.deepEqual(calls, [{ name: 'auth', args: ['passenger'] }, { name: 'auth', args: ['conductor'] }]);
    }
  }
});

test('ticket readiness GET returns a capability without looking up or consuming a ticket', async () => {
  const { calls, handlers } = harness();
  const body = await responseJSON(await handlers.ticketsGET(read('tickets/verify')), 200);
  assert.equal(body.ok, true);
  assert.equal(body.payment.canVerifyTickets, false);
  assert.deepEqual(calls, [{ name: 'auth', args: ['conductor'] }]);
});
