import assert from 'node:assert/strict';
import { before, test } from 'node:test';
import { Client } from 'pg';

const URL_ = 'postgres://twende:twende@127.0.0.1:5432/twende_deletion';
const PIN = '246810';
let n = 0;
const phone = () => `097${String(1000000 + ++n * 37)}`;

before(async () => {
  const admin = new Client({ connectionString: 'postgres://twende:twende@127.0.0.1:5432/postgres' });
  await admin.connect();
  await admin.query('DROP DATABASE IF EXISTS twende_deletion');
  await admin.query('CREATE DATABASE twende_deletion');
  await admin.end();
  process.env.DATABASE_URL = URL_;
  process.env.DATABASE_URL_UNPOOLED = URL_;
  process.env.TWENDE_ENV = 'demo';
  const { getDb } = await import('../lib/db');
  const { readFile } = await import('node:fs/promises');
  await (await getDb()).exec(await readFile(new URL('../migrations/003_collection_ledger.sql', import.meta.url), 'utf8'));
});

async function load() {
  const [service, deletion, { getDb }] = await Promise.all([import('../lib/service'), import('../lib/account-deletion'), import('../lib/db')]);
  return { ...service, ...deletion, db: await getDb() };
}

async function rider() {
  const s = await load();
  const number = phone();
  const made = await s.signupPassenger({ name: 'Mary Banda', phone: number, pin: PIN, network: 'mtn' });
  assert.ok(made.ok, JSON.stringify(made));
  const login = await s.authenticate(number, PIN);
  assert.ok(login.ok);
  return { id: login.user.id, number, stored: login.user.phone };
}

async function fleet() {
  const s = await load();
  const number = phone();
  assert.ok((await s.signupOperator({ name: 'Joseph Phiri', company: 'Phiri Buses', phone: number, pin: PIN, network: 'mtn' })).ok);
  const login = await s.authenticate(number, PIN);
  assert.ok(login.ok);
  const conductorPhone = phone();
  const made = await s.registerConductor(login.user.id, 'Peter Zulu', conductorPhone, PIN, null);
  assert.ok(made.ok, JSON.stringify(made));
  const conductor = await s.authenticate(conductorPhone, PIN);
  assert.ok(conductor.ok);
  const busId = `bus_test_${++n}`;
  await s.db.run(`INSERT INTO buses (id, fleet_number, plate, route, status, owner_id, conductor_id, created_at) VALUES (?, ?, 'BAZ 1', 'Kulima - Chilenje', 'active', ?, ?, ?)`,
    busId, `9${n}`, login.user.id, conductor.user.id, Date.now());
  return { operator: { id: login.user.id, number }, conductor: { id: conductor.user.id, number: conductorPhone }, busId };
}

test('deletion needs the typed confirmation, the right PIN and the right role', async () => {
  const s = await load();
  const user = await rider();
  assert.deepEqual(await s.deleteAccount(user.id, 'passenger', PIN, 'yes'), { ok: false, message: 'Type DELETE to confirm.' });
  assert.equal((await s.deleteAccount(user.id, 'passenger', '000000', 'DELETE')).ok, false);
  assert.equal((await s.deleteAccount(user.id, 'operator', PIN, 'DELETE')).ok, false);
  assert.ok((await s.authenticate(user.number, PIN)).ok);
});

test('wrong PINs are rate limited', async () => {
  const s = await load();
  const user = await rider();
  for (let i = 0; i < 5; i += 1) await s.deleteAccount(user.id, 'passenger', '000000', 'DELETE');
  const limited = await s.deleteAccount(user.id, 'passenger', PIN, 'DELETE');
  assert.ok(!limited.ok && /Too many/.test(limited.message));
});

test('a rider is erased, signed out everywhere, and only nameless accounting stays', async () => {
  const s = await load();
  const user = await rider();
  const { busId } = await fleet();
  const now = Date.now();
  for (const id of ['a', 'b']) await s.db.run('INSERT INTO sessions (id, user_id, expires_at) VALUES (?, ?, ?)', `${user.id}${id}`, user.id, now + 60_000);
  assert.ok((await s.topUp(user.id, 'mtn', user.number, '50', 'deletion-topup-1')).ok);
  await s.db.run(`INSERT INTO rides (id, passenger_id, passenger_label, bus_id, amount_ngwee, code, status, created_at, route_snapshot)
    VALUES (?, ?, 'Mary B.', ?, 500, 'AAAA', 'pending', ?, 'x')`, `ride_${user.id}`, user.id, busId, now);
  const owner = await s.db.get<{ owner_id: string }>('SELECT owner_id FROM buses WHERE id = ?', busId);
  await s.db.run(`INSERT INTO lost_items (id, ride_id, passenger_id, bus_id, owner_id, category, description, photo_data, status, source, created_at)
    VALUES (?, ?, ?, ?, ?, 'bag', 'Bag with NRC of Mary Banda', 'data:image/png;base64,AA', 'reported', 'passenger', ?)`, `lost_${user.id}`, `ride_${user.id}`, user.id, busId, owner!.owner_id, now);
  await s.db.run(`INSERT INTO sms_messages (id, to_phone, body, status, created_at) VALUES (?, ?, 'hi Mary', 'logged', ?)`, `sms_${user.id}`, user.stored, now);

  assert.deepEqual(await s.deleteAccount(user.id, 'passenger', PIN, ' delete '), { ok: true });

  assert.equal(await s.getSessionAccount(`${user.id}a`), null);
  assert.equal((await s.authenticate(user.number, PIN)).ok, false);
  assert.equal((await s.deleteAccount(user.id, 'passenger', PIN, 'DELETE')).ok, false);
  const text = JSON.stringify(await Promise.all(['users', 'rides', 'lost_items', 'sms_messages', 'notifications', 'wallet_transactions', 'support_messages'].map(
    (table) => s.db.all(`SELECT * FROM ${table} WHERE ${table}::text LIKE ?`, `%${user.id}%`))));
  assert.doesNotMatch(text, /Mary|Banda|data:image/);
  assert.ok(!text.includes(user.stored));
  const ledger = await s.db.get<{ n: string }>('SELECT count(*) AS n FROM wallet_transactions WHERE user_id = ?', user.id);
  assert.ok(Number(ledger!.n) > 0);
  assert.equal((await s.db.get<{ status: string }>('SELECT status FROM rides WHERE id = ?', `ride_${user.id}`))!.status, 'void');
  // The number is free for a new, unrelated account.
  assert.ok((await s.signupPassenger({ name: 'New Person', phone: user.number, pin: '135791', network: 'mtn' })).ok);
  const again = await s.authenticate(user.number, '135791');
  assert.ok(again.ok && again.user.id !== user.id);
});

test('real money on the account must be settled first', async () => {
  const s = await load();
  const user = await rider();
  assert.ok((await s.topUp(user.id, 'mtn', user.number, '20', 'deletion-topup-2')).ok);
  const id = '11111111-1111-4111-8111-111111111111';
  await s.db.run("INSERT INTO payment_collections (id, rider_id, request_key, provider, merchant, amount_ngwee, currency) VALUES (?, ?, 'k', 'p', 'm', 2000, 'ZMW')", id, user.id);
  await s.db.run("INSERT INTO payment_collection_postings (collection_id, provider, merchant, provider_transaction, amount_ngwee, currency) VALUES (?, 'p', 'm', 't', 2000, 'ZMW')", id);
  const blocked = await s.deleteAccount(user.id, 'passenger', PIN, 'DELETE');
  assert.ok(!blocked.ok && /refund/.test(blocked.message));
  assert.ok((await s.authenticate(user.number, PIN)).ok);
});

test('a conductor leaves the bus, the shift ends and the operator is told', async () => {
  const s = await load();
  const f = await fleet();
  await s.db.run('INSERT INTO shifts (id, conductor_id, bus_id, started_at, expires_at) VALUES (?, ?, ?, ?, ?)', `sh_${f.busId}`, f.conductor.id, f.busId, Date.now(), Date.now() + 60_000);
  assert.deepEqual(await s.deleteAccount(f.conductor.id, 'conductor', PIN, 'DELETE'), { ok: true });
  assert.equal((await s.db.get<{ conductor_id: string | null }>('SELECT conductor_id FROM buses WHERE id = ?', f.busId))!.conductor_id, null);
  assert.ok((await s.db.get<{ ended_at: number }>('SELECT ended_at FROM shifts WHERE id = ?', `sh_${f.busId}`))!.ended_at);
  const notices = await s.listNotifications(f.operator.id);
  assert.ok(notices.some((notice) => /deleted their Twende account/.test(notice.body)));
  assert.ok((await s.authenticate(f.operator.number, PIN)).ok);
});

test('an operator with a payout in progress waits; otherwise the fleet closes', async () => {
  const s = await load();
  const f = await fleet();
  await s.db.run("INSERT INTO payouts (id, owner_id, amount_ngwee, status, network, destination, created_at) VALUES (?, ?, 100, 'reserved', 'mtn', '0971', ?)", `po_${f.busId}`, f.operator.id, Date.now());
  assert.equal((await s.deleteAccount(f.operator.id, 'operator', PIN, 'DELETE')).ok, false);
  await s.db.run("UPDATE payouts SET status = 'paid' WHERE id = ?", `po_${f.busId}`);
  assert.deepEqual(await s.deleteAccount(f.operator.id, 'operator', PIN, 'DELETE'), { ok: true });
  const bus = await s.db.get<{ status: string; plate: string; conductor_id: string | null }>('SELECT * FROM buses WHERE id = ?', f.busId);
  assert.equal(bus!.status, 'offline');
  assert.equal(bus!.plate, 'Removed');
  assert.equal((await s.authenticate(f.operator.number, PIN)).ok, false);
  const conductor = await s.db.get<{ conductor_closes_at: number }>('SELECT conductor_closes_at FROM users WHERE id = ?', f.conductor.id);
  assert.ok(Number(conductor!.conductor_closes_at) > Date.now());
});
