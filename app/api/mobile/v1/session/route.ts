import { createSession, destroySession, getCurrentUser } from '@/lib/auth';
import { authenticate, getPublicUser } from '@/lib/service';
import { beginOperatorVerification, completeOperatorVerification } from '@/lib/operator-verification';
import { requiresOperatorSms } from '@/lib/operator-sms-policy';
import { endShift } from '@/lib/tracking';
import { mobileApiUnavailable, mobileError, mobileJson, mobileRole, parseMobileLogin, readMobileJson, validMobileOrigin } from '@/lib/mobile/request';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

export async function GET(request: Request) {
  const unavailable = mobileApiUnavailable();
  if (unavailable) return unavailable;
  const role = mobileRole(new URL(request.url).searchParams.get('role'));
  if (!role) return mobileError('Choose a valid account role.', 400);
  try {
    const user = await getCurrentUser(role);
    return user ? mobileJson({ ok: true, user }) : mobileError('Sign in to continue.', 401);
  } catch {
    return mobileError('We could not check your session. Try again.', 500);
  }
}

export async function POST(request: Request) {
  const unavailable = mobileApiUnavailable();
  if (unavailable) return unavailable;
  const input = await readMobileJson(request);
  if (!input.ok) return mobileError(input.message, input.status);
  const login = parseMobileLogin(input.body);
  if (!login) return mobileError('Enter your account role, phone number and six-digit PIN, or your operator verification code.', 400);
  try {
    if (login.step === 'sms') {
      if (!requiresOperatorSms()) return mobileError('Restart sign-in to continue with your PIN.', 400);
      const account = await completeOperatorVerification(login.code);
      // A rejected challenge is not an expired authenticated session. Keep the
      // client challenge cookie so the remaining OTP attempts remain usable.
      if (!account) return mobileError('That code could not be verified. Try again or restart sign-in.', 400);
      const user = await getPublicUser(account.user_id);
      if (!user || user.role !== 'operator') return mobileError('Restart sign-in to continue.', 401);
      const created = await createSession(account.user_id, 'operator', { pinHash: account.pin_hash, operatorVerified: true });
      if (!created) return mobileError('Restart sign-in to continue.', 401);
      return mobileJson({ ok: true, user });
    }

    const authenticated = await authenticate(login.phone, login.pin);
    if (!authenticated.ok) return mobileError(authenticated.message, 401);
    if (authenticated.user.role !== login.role) return mobileError('Use the sign-in for your account role.', 403);
    if (login.role === 'operator' && requiresOperatorSms()) {
      const sent = await beginOperatorVerification(authenticated.user.id, authenticated.user.phone, authenticated.pinHash);
      return sent
        ? mobileJson({ ok: true, step: 'sms' })
        : mobileError('We could not send a verification code. Wait a minute and try again.', 503);
    }
    const created = await createSession(authenticated.user.id, login.role, { pinHash: authenticated.pinHash });
    if (!created) return mobileError('Restart sign-in to continue.', 401);
    return mobileJson({ ok: true, user: authenticated.user });
  } catch {
    return mobileError('Sign-in is temporarily unavailable. Try again.', 500);
  }
}

export async function DELETE(request: Request) {
  const unavailable = mobileApiUnavailable();
  if (unavailable) return unavailable;
  if (!validMobileOrigin(request)) return mobileError('Invalid request origin.', 403);
  const role = mobileRole(new URL(request.url).searchParams.get('role'));
  if (!role) return mobileError('Choose a valid account role.', 400);
  try {
    const user = await getCurrentUser(role);
    if (user?.role === 'conductor') await endShift(user.id);
    await destroySession(role);
    return mobileJson({ ok: true });
  } catch {
    return mobileError('We could not end your session. Try again.', 500);
  }
}
