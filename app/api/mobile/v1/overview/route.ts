import { getCurrentUser } from '@/lib/auth';
import { getConductorHome, getPassengerHome, listNotifications, listOwnerBuses } from '@/lib/service';
import { mobileApiUnavailable, mobileError, mobileJson, mobileRole } from '@/lib/mobile/request';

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
    // The current backend deliberately disables live payments. Do not advertise a
    // live provider based merely on an arbitrary environment-variable value.
    const paymentMode = process.env.TWENDE_ENV !== 'production'
      && (process.env.PAYMENT_PROVIDER ?? 'simulated') === 'simulated' ? 'simulated' : 'unavailable';

    if (role === 'passenger') {
      const [home, notices] = await Promise.all([getPassengerHome(user.id), listNotifications(user.id)]);
      return mobileJson({ ok: true, user, balanceNgwee: home.balanceNgwee, buses: [], rides: home.rides, notices, paymentMode });
    }
    if (role === 'conductor') {
      const [home, notices] = await Promise.all([getConductorHome(user.id), listNotifications(user.id)]);
      const buses = home.bus ? [{ id: home.bus.id, fleetNumber: home.bus.fleet_number, route: home.bus.route }] : [];
      return mobileJson({ ok: true, user, todayRides: Number(home.todayRides), todayNgwee: Number(home.todayNgwee), buses, rides: [], notices, paymentMode });
    }
    const [owned, notices] = await Promise.all([listOwnerBuses(user.id), listNotifications(user.id)]);
    const buses = owned.map((bus) => ({ id: bus.id, fleetNumber: bus.fleetNumber, route: bus.route }));
    return mobileJson({ ok: true, user, buses, rides: [], notices, paymentMode });
  } catch {
    return mobileError('We could not load your account. Try again.', 500);
  }
}
