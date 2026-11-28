import { getCurrentUser } from '@/lib/auth';
import { listNotifications, markNotificationRead } from '@/lib/service';
import { mobileApiUnavailable, mobileError, mobileJson, mobileRole, parseNotificationRead, readMobileJson } from '@/lib/mobile/request';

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
    return mobileJson({ ok: true, notices: await listNotifications(user.id) });
  } catch {
    return mobileError('We could not load notifications. Try again.', 500);
  }
}

export async function PATCH(request: Request) {
  const unavailable = mobileApiUnavailable();
  if (unavailable) return unavailable;
  const input = await readMobileJson(request);
  if (!input.ok) return mobileError(input.message, input.status);
  const selection = parseNotificationRead(input.body);
  if (!selection) return mobileError('Choose a valid notification and account role.', 400);
  try {
    const user = await getCurrentUser(selection.role);
    if (!user) return mobileError('Sign in to continue.', 401);
    // Existing service applies both user_id and notification id in the UPDATE.
    await markNotificationRead(user.id, selection.id);
    return mobileJson({ ok: true });
  } catch {
    return mobileError('We could not update the notification. Try again.', 500);
  }
}
