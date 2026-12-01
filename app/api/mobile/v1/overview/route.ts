import { getCurrentUser } from '@/lib/auth';
import { getConductorHome, getPassengerHome, listNotifications, listOwnerBuses } from '@/lib/service';
import { mobileApiUnavailable, mobileError, mobileJson, mobileRole } from '@/lib/mobile/request';
import { nativePaymentCapability } from '@/lib/mobile/payment-capability';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

export async function GET(request: Request) {
  const unavailable = mobileApiUnavailable();
  if (unavailable) return unavailable;
  const role = mobileRole(new URL(request.url).searchParams.get('role'));
  if (!role) return mobileError('Choose a valid account role.', 400);
  try {
    const user = await getCurrentUser(role);
    if (!user) return mobileError('Sign in to continue.', 401);
    // The official native API must not offer simulated money as live payments,
    // even if this host still has historical demo environment variables.
    const payment = nativePaymentCapability();
    const paymentMode = payment.mode;

    if (role === 'passenger') {
      const [home, notices] = await Promise.all([getPassengerHome(user.id), listNotifications(user.id)]);
      return mobileJson({ ok: true, user, balanceNgwee: home.balanceNgwee, buses: [], rides: home.rides, notices, paymentMode, payment });
    }
    if (role === 'conductor') {
      const [home, notices] = await Promise.all([getConductorHome(user.id), listNotifications(user.id)]);
      const buses = home.bus ? [{ id: home.bus.id, fleetNumber: home.bus.fleet_number, route: home.bus.route }] : [];
      return mobileJson({ ok: true, user, todayRides: Number(home.todayRides), todayNgwee: Number(home.todayNgwee), buses, rides: [], notices, paymentMode, payment });
    }
    const [owned, notices] = await Promise.all([listOwnerBuses(user.id), listNotifications(user.id)]);
    const buses = owned.map((bus) => ({ id: bus.id, fleetNumber: bus.fleetNumber, route: bus.route }));
    return mobileJson({ ok: true, user, buses, rides: [], notices, paymentMode, payment });
  } catch {
    return mobileError('We could not load your account. Try again.', 500);
  }
}
