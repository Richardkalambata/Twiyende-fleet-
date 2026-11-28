import assert from 'node:assert/strict';
import test from 'node:test';
import { mobileApiUnavailable, mobileError, mobileRole, parseMobileLogin, parseNotificationRead, readMobileJson, validMobileOrigin } from '../lib/mobile/request.ts';

const origin = 'https://twende.example';

test('native API requires an explicit server opt-in', () => {
  const previous = process.env.TWENDE_NATIVE_API_ENABLED;
  try {
    delete process.env.TWENDE_NATIVE_API_ENABLED;
    assert.equal(mobileApiUnavailable()?.status, 503);
    process.env.TWENDE_NATIVE_API_ENABLED = 'true';
    assert.equal(mobileApiUnavailable()?.status, 503);
    process.env.TWENDE_NATIVE_API_ENABLED = '1';
    assert.equal(mobileApiUnavailable(), null);
  } finally {
    if (previous === undefined) delete process.env.TWENDE_NATIVE_API_ENABLED;
    else process.env.TWENDE_NATIVE_API_ENABLED = previous;
  }
});

function request(body, extraHeaders = {}) {
  return new Request(`${origin}/api/mobile/v1/session`, {
    method: 'POST',
    headers: { Origin: origin, 'Content-Type': 'application/json', ...extraHeaders },
    body,
  });
}

test('mutations reject absent, null, and foreign origins including DELETE', async () => {
  for (const incoming of ['null', 'https://evil.example', 'https://twende.example.evil.example']) {
    const result = await readMobileJson(request('{}', { Origin: incoming }));
    assert.equal(result.ok, false);
    assert.equal(result.status, 403);
  }
  assert.equal(validMobileOrigin(new Request(`${origin}/api/mobile/v1/session?role=operator`, { method: 'DELETE' })), false);
  assert.equal(validMobileOrigin(new Request(`${origin}/api/mobile/v1/session?role=operator`, { method: 'DELETE', headers: { Origin: origin } })), true);
});

test('native JSON reader rejects browser form content, malformed JSON, arrays, and null', async () => {
  assert.equal((await readMobileJson(request('{}', { 'Content-Type': 'text/plain' }))).status, 415);
  for (const body of ['{', '[]', 'null', '123']) {
    assert.equal((await readMobileJson(request(body))).status, 400);
  }
  assert.deepEqual(await readMobileJson(request('{"role":"passenger"}')), { ok: true, body: { role: 'passenger' } });
});

test('body limit uses actual UTF-8 bytes even with a false Content-Length', async () => {
  const oversized = JSON.stringify({ phone: 'a'.repeat(4_096) });
  assert.equal((await readMobileJson(request(oversized))).status, 413);
  assert.equal((await readMobileJson(request(oversized, { 'Content-Length': '2' }))).status, 413);
  assert.equal((await readMobileJson(request('{}', { 'Content-Length': '99999' }))).status, 413);
  const multibyte = request(JSON.stringify({ phone: '🙂'.repeat(1_100) }));
  assert.equal((await readMobileJson(multibyte)).status, 413);
});

test('login schemas cannot use role aliases or client-supplied verification proof', () => {
  assert.equal(mobileRole('owner'), null);
  assert.equal(mobileRole('business'), null);
  assert.equal(mobileRole('__proto__'), null);
  const pin = { role: 'operator', phone: '+260970000000', pin: '654321' };
  assert.deepEqual(parseMobileLogin(pin), { step: 'pin', ...pin });
  assert.equal(parseMobileLogin({ ...pin, operatorVerified: true }), null);
  assert.equal(parseMobileLogin({ ...pin, role: 'owner' }), null);
  assert.equal(parseMobileLogin({ ...pin, pin: 654321 }), null);
  assert.equal(parseMobileLogin({ ...pin, pin: '1234' }), null);
  assert.equal(parseMobileLogin({ role: 'passenger', code: '654321' }), null);
  assert.equal(parseMobileLogin({ ...pin, code: '654321' }), null);
  assert.deepEqual(parseMobileLogin({ role: 'operator', code: '654321' }), { step: 'sms', role: 'operator', code: '654321' });
});

test('notification updates only accept bounded IDs and the authenticated role selector', () => {
  assert.deepEqual(parseNotificationRead({ role: 'passenger', id: 'ntf_abc' }), { role: 'passenger', id: 'ntf_abc' });
  assert.equal(parseNotificationRead({ role: 'passenger', id: 'ntf_abc', userId: 'another-user' }), null);
  assert.equal(parseNotificationRead({ role: 'passenger', id: '../operator' }), null);
  assert.equal(parseNotificationRead({ role: 'passenger', id: 'a'.repeat(101) }), null);
});

test('API errors do not allow private responses to be cached', async () => {
  const response = mobileError('Sign in to continue.', 401);
  assert.equal(response.status, 401);
  assert.equal(response.headers.get('Cache-Control'), 'private, no-store');
  assert.equal(response.headers.get('Vary'), 'Cookie');
  assert.deepEqual(await response.json(), { ok: false, message: 'Sign in to continue.' });
});
