import { createHash, randomBytes } from 'node:crypto';
import { allowAttempt } from './attempt-limit';
import { getDb } from './db';
import { normalizePhone, phoneToTel } from './phone';
import { verifyRequest } from './twilio-verify';

export const SIGNUP_TTL = 300;
const digest = (value: string) => createHash('sha256').update(value).digest('hex');

function signupService() {
  const { TWILIO_SIGNUP_SERVICE_SID: sid, TWILIO_API_KEY, TWILIO_API_SECRET,
    TWILIO_PIN_RESET_SERVICE_SID, TWILIO_VERIFY_SERVICE_SID } = process.env;
  if (!sid || !/^VA[a-f\d]{32}$/i.test(sid) || !TWILIO_API_KEY || !TWILIO_API_SECRET) return null;
  if ([TWILIO_PIN_RESET_SERVICE_SID, TWILIO_VERIFY_SERVICE_SID].some(other => other?.toLowerCase() === sid.toLowerCase())) return null;
  return sid;
}

export function riderSignupMode() {
  if (process.env.TWENDE_ENV !== 'production') return 'demo';
  return signupService() ? 'verify' : 'unavailable';
}

export async function requestRiderCode(input: string) {
  const service = signupService();
  const phone = normalizePhone(input);
  if (!phone || !service || riderSignupMode() !== 'verify') return null;
  const db = await getDb();
  const now = Date.now();
  const phoneKey = digest(phone);
  if (!await allowAttempt('signup-send:' + phoneKey, 1, 60_000, now)
    || !await allowAttempt('signup-hour:' + phoneKey, 5, 3_600_000, now)
    || !await allowAttempt('signup-total', 100, 3_600_000, now)) return null;
  await db.run('DELETE FROM rider_signups WHERE expires_at <= ?', now);
  const reply = await verifyRequest(service, 'Verifications', { To: phoneToTel(phone), Channel: 'sms' });
  if (reply?.status !== 'pending' || !/^VE[a-f\d]{32}$/i.test(reply.sid)) return null;
  const token = randomBytes(32).toString('hex');
  await db.run('INSERT INTO rider_signups (id, phone_hash, provider_sid, expires_at) VALUES (?, ?, ?, ?) ON CONFLICT (phone_hash) DO UPDATE SET id = EXCLUDED.id, provider_sid = EXCLUDED.provider_sid, expires_at = EXCLUDED.expires_at, attempts = 0',
    digest(token), phoneKey, reply.sid, now + SIGNUP_TTL * 1000);
  return { phone, token };
}

export async function verifyRiderCode(phone: string, token: string, code: string) {
  const service = signupService();
  if (!service || !/^[a-f\d]{64}$/.test(token) || !/^\d{6}$/.test(code)) return false;
  const db = await getDb();
  const id = digest(token), phoneKey = digest(phone);
  const challenge = await db.get<{ provider_sid: string }>(
    'UPDATE rider_signups SET attempts = attempts + 1 WHERE id = ? AND phone_hash = ? AND expires_at > ? AND attempts < 5 RETURNING provider_sid',
    id, phoneKey, Date.now());
  if (!challenge || !await allowAttempt('signup-check:' + phoneKey, 5, 300_000)) return false;
  const check = await verifyRequest(service, 'VerificationCheck', { VerificationSid: challenge.provider_sid, Code: code });
  if (check?.status !== 'approved' || check.sid !== challenge.provider_sid) return false;
  const consumed = await db.run('DELETE FROM rider_signups WHERE id = ? AND phone_hash = ? AND expires_at > ?', id, phoneKey, Date.now());
  return consumed.changes === 1;
}
