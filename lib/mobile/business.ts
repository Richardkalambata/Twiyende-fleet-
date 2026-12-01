import { createHash } from 'node:crypto';
import type { BusOption, BusPerformance, ConductorOption, PublicUser, Receipt, Role } from '../types';
import { parseFare } from '../money';
import { nativePaymentCapability } from './payment-capability';
import { mobileApiUnavailable, mobileError, mobileJson, readMobileJson } from './request';

type BusinessDependencies = {
  getCurrentUser(role: Role): Promise<PublicUser | null>;
  getFareBusOption(fleetNumber: string): Promise<BusOption | null>;
  getBalance(userId: string): Promise<number>;
  getReceipt(userId: string, rideId: string): Promise<Receipt | null>;
  listOwnerBuses(ownerId: string): Promise<BusPerformance[]>;
  listConductors(ownerId: string): Promise<ConductorOption[]>;
  assignConductor(ownerId: string, busId: string, conductorId: string | null): Promise<
    { ok: true } | { ok: false; message: string }>;
};

const validId = (value: unknown): value is string =>
  typeof value === 'string' && /^[A-Za-z0-9_-]{1,100}$/.test(value);
const validRequestId = (value: unknown): value is string =>
  typeof value === 'string' && /^[A-Za-z0-9_-]{12,80}$/.test(value);
const validFleet = (value: unknown): value is string =>
  typeof value === 'string' && /^\d{1,4}$/.test(value);
const onlyKeys = (body: Record<string, unknown>, keys: string[]) =>
  Object.keys(body).every((key) => keys.includes(key));

function paymentsUnavailable() {
  const payment = nativePaymentCapability();
  return mobileJson({ ok: false, code: payment.reasonCode, message: payment.message, payment }, 503);
}

/**
 * Dependencies keep transport/auth boundaries independently testable. Production
 * routes below bind only the real role-session and owner-scoped services.
 * Deliberately no payment or verifyCode dependency exists: those demo-era money
 * paths must not be reachable while trusted live funding is unavailable.
 */
export function createMobileBusinessHandlers(dependencies: BusinessDependencies) {
  async function currentUser(role: Role) {
    const user = await dependencies.getCurrentUser(role);
    return user?.role === role ? user : null;
  }

  async function faresGET(request: Request): Promise<Response> {
    const unavailable = mobileApiUnavailable();
    if (unavailable) return unavailable;
    try {
      const user = await currentUser('passenger');
      if (!user) return mobileError('Sign in to continue.', 401);
      const query = new URL(request.url).searchParams;
      const keys = [...query.keys()];
      if (keys.length !== 1 || !['fleetNumber', 'rideId', 'requestId'].includes(keys[0])) {
        return mobileError('Choose one bus or journey record.', 400);
      }
      const value = query.get(keys[0]);
      const payment = nativePaymentCapability();
      if (keys[0] === 'fleetNumber') {
        if (!validFleet(value)) return mobileError('Enter a valid bus number.', 400);
        const bus = await dependencies.getFareBusOption(value);
        if (!bus) return mobileError('That bus is not accepting Twende fares.', 404);
        const balanceNgwee = await dependencies.getBalance(user.id);
        return mobileJson({
          ok: true,
          bus: {
            fleetNumber: bus.fleetNumber, route: bus.route, status: bus.status,
            defaultFareNgwee: bus.defaultFareNgwee ?? 500, fareNgwee: bus.fareNgwee ?? [],
          },
          balanceNgwee, payment,
        });
      }
      if (keys[0] === 'requestId' ? !validRequestId(value) : !validId(value)) {
        return mobileError('Choose a valid journey record.', 400);
      }
      // This is the existing payFare idempotency key derivation. A missing
      // receipt is not proof that an earlier ambiguous request cannot commit.
      const rideId = keys[0] === 'requestId'
        ? `ride_${createHash('sha256').update(JSON.stringify([user.id, value])).digest('hex')}`
        : value as string;
      const receipt = await dependencies.getReceipt(user.id, rideId);
      if (!receipt) return mobileJson({ ok: false, code: 'RECEIPT_NOT_FOUND', message: 'That journey record could not be found.' }, 404);
      // Legacy status is a database journey state, not proof of live funding.
      return mobileJson({ ok: true, receipt: { ...receipt, fundingVerified: false }, payment });
    } catch {
      return mobileError('We could not load the fare details. Try again.', 500);
    }
  }

  async function faresPOST(request: Request): Promise<Response> {
    const unavailable = mobileApiUnavailable();
    if (unavailable) return unavailable;
    const input = await readMobileJson(request);
    if (!input.ok) return mobileError(input.message, input.status);
    const { body } = input;
    if (!onlyKeys(body, ['fleetNumber', 'fare', 'requestId']) || !validFleet(body.fleetNumber)
      || typeof body.fare !== 'string' || body.fare.length > 16 || parseFare(body.fare) == null
      || !validRequestId(body.requestId)) return mobileError('Choose a valid bus, fare and payment request.', 400);
    try {
      if (!await currentUser('passenger')) return mobileError('Sign in to continue.', 401);
      // Do not call payFare, topUp or a simulated provider. This remains closed
      // in demo as well as production until a reviewed live-money path exists.
      return paymentsUnavailable();
    } catch {
      return mobileError('We could not check payment availability. Try again.', 500);
    }
  }

  async function assignmentsGET(request: Request): Promise<Response> {
    const unavailable = mobileApiUnavailable();
    if (unavailable) return unavailable;
    try {
      const user = await currentUser('operator');
      if (!user) return mobileError('Sign in to continue.', 401);
      if ([...new URL(request.url).searchParams.keys()].length) return mobileError('Invalid assignment request.', 400);
      const [buses, conductors] = await Promise.all([
        dependencies.listOwnerBuses(user.id), dependencies.listConductors(user.id),
      ]);
      return mobileJson({
        ok: true,
        buses: buses.map((bus) => ({
          id: bus.id, fleetNumber: bus.fleetNumber, route: bus.route, status: bus.status,
          conductorId: bus.conductorId, conductorName: bus.conductorName,
        })),
        conductors: conductors.map((conductor) => ({
          id: conductor.id, shortName: conductor.shortName, busFleet: conductor.busFleet,
        })),
      });
    } catch {
      return mobileError('We could not load your fleet assignments. Try again.', 500);
    }
  }

  async function assignmentsPATCH(request: Request): Promise<Response> {
    const unavailable = mobileApiUnavailable();
    if (unavailable) return unavailable;
    const input = await readMobileJson(request);
    if (!input.ok) return mobileError(input.message, input.status);
    const { body } = input;
    if (!onlyKeys(body, ['busId', 'conductorId']) || !validId(body.busId)
      || !(body.conductorId === null || validId(body.conductorId))) {
      return mobileError('Choose a valid bus and conductor, or remove the assignment.', 400);
    }
    try {
      const user = await currentUser('operator');
      if (!user) return mobileError('Sign in to continue.', 401);
      // The existing transactional service checks both resources belong to
      // this operator, serializes assignments, and ends displaced shifts.
      const result = await dependencies.assignConductor(user.id, body.busId, body.conductorId);
      return result.ok ? mobileJson({ ok: true }) : mobileError(result.message, 422);
    } catch {
      return mobileError('We could not update the assignment. Refresh your fleet before trying again.', 500);
    }
  }

  async function ticketsPOST(request: Request): Promise<Response> {
    const unavailable = mobileApiUnavailable();
    if (unavailable) return unavailable;
    const input = await readMobileJson(request);
    if (!input.ok) return mobileError(input.message, input.status);
    const { body } = input;
    if (!onlyKeys(body, ['code']) || typeof body.code !== 'string' || !/^[A-Za-z0-9]{4}$/.test(body.code)) {
      return mobileError('Enter the four-character fare code.', 400);
    }
    try {
      if (!await currentUser('conductor')) return mobileError('Sign in to continue.', 401);
      // verifyCode accepts legacy/demo-funded rides. No current per-ride proof
      // establishes trusted live funding, so never mutate those as paid fares.
      return paymentsUnavailable();
    } catch {
      return mobileError('We could not check ticket verification availability. Try again.', 500);
    }
  }

  async function ticketsGET(request: Request): Promise<Response> {
    const unavailable = mobileApiUnavailable();
    if (unavailable) return unavailable;
    try {
      if (!await currentUser('conductor')) return mobileError('Sign in to continue.', 401);
      if ([...new URL(request.url).searchParams.keys()].length) return mobileError('Invalid ticket capability request.', 400);
      // Read-only readiness/capability endpoint. GET never looks up or consumes
      // a code and therefore cannot turn a monitoring probe into verification.
      return mobileJson({ ok: true, payment: nativePaymentCapability() });
    } catch {
      return mobileError('We could not check ticket verification availability. Try again.', 500);
    }
  }

  return { faresGET, faresPOST, assignmentsGET, assignmentsPATCH, ticketsGET, ticketsPOST };
}
