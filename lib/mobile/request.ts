import type { Role } from '../types';

const MAX_BODY_BYTES = 4_096;

export function mobileRole(value: unknown): Role | null {
  return value === 'passenger' || value === 'conductor' || value === 'operator' ? value : null;
}

export function mobileJson(body: unknown, status = 200): Response {
  return Response.json(body, {
    status,
    headers: {
      'Cache-Control': 'private, no-store',
      'X-Content-Type-Options': 'nosniff',
      Vary: 'Cookie',
    },
  });
}

export function mobileError(message: string, status: number): Response {
  return mobileJson({ ok: false, message }, status);
}

/** A preview deployment must explicitly opt in to this incomplete native API. */
export function mobileApiUnavailable(): Response | null {
  return process.env.TWENDE_NATIVE_API_ENABLED === '1'
    ? null
    : mobileError('Native sign-in is not available on this server yet.', 503);
}

/** Native URLSession callers explicitly send their configured API origin. */
export function validMobileOrigin(request: Request): boolean {
  const url = new URL(request.url);
  // Match the existing tracking endpoints: the Node adapter can use an internal host.
  const host = request.headers.get('host') || url.host;
  return request.headers.get('origin') === `${url.protocol}//${host}`;
}

type InputResult = { ok: true; body: Record<string, unknown> } |
  { ok: false; message: string; status: number };

export async function readMobileJson(request: Request): Promise<InputResult> {
  if (!validMobileOrigin(request)) return { ok: false, message: 'Invalid request origin.', status: 403 };
  const contentType = request.headers.get('content-type')?.split(';', 1)[0]?.trim().toLowerCase();
  if (contentType !== 'application/json') return { ok: false, message: 'Expected JSON.', status: 415 };
  const length = request.headers.get('content-length');
  if (length != null && (!/^\d+$/.test(length) || Number(length) > MAX_BODY_BYTES)) {
    return { ok: false, message: 'Request too large.', status: 413 };
  }
  const reader = request.body?.getReader();
  if (!reader) return { ok: false, message: 'Invalid request.', status: 400 };
  const decoder = new TextDecoder('utf-8', { fatal: true });
  let size = 0;
  let text = '';
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_BODY_BYTES) {
        await reader.cancel();
        return { ok: false, message: 'Request too large.', status: 413 };
      }
      text += decoder.decode(value, { stream: true });
    }
    const body: unknown = JSON.parse(text + decoder.decode());
    if (body && typeof body === 'object' && !Array.isArray(body)) {
      return { ok: true, body: body as Record<string, unknown> };
    }
  } catch {
    // Malformed input and broken streams are client errors; never reflect input.
  } finally {
    reader.releaseLock();
  }
  return { ok: false, message: 'Invalid request.', status: 400 };
}

export type MobileLogin =
  | { step: 'pin'; role: Role; phone: string; pin: string }
  | { step: 'sms'; role: 'operator'; code: string };

export function parseMobileLogin(body: Record<string, unknown>): MobileLogin | null {
  const role = mobileRole(body.role);
  if (!role) return null;
  if ('code' in body) {
    if (role !== 'operator' || Object.keys(body).some((key) => key !== 'role' && key !== 'code')
      || typeof body.code !== 'string' || !/^\d{6}$/.test(body.code)) return null;
    return { step: 'sms', role, code: body.code };
  }
  if (Object.keys(body).some((key) => !['role', 'phone', 'pin'].includes(key))
    || typeof body.phone !== 'string' || body.phone.length < 1 || body.phone.length > 32
    || typeof body.pin !== 'string' || !/^\d{6}$/.test(body.pin)) return null;
  return { step: 'pin', role, phone: body.phone, pin: body.pin };
}

export function parseNotificationRead(body: Record<string, unknown>): { role: Role; id: string } | null {
  const role = mobileRole(body.role);
  if (!role || Object.keys(body).some((key) => key !== 'role' && key !== 'id')
    || typeof body.id !== 'string' || !/^[A-Za-z0-9_-]{1,100}$/.test(body.id)) return null;
  return { role, id: body.id };
}
