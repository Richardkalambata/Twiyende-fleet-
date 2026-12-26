import { allowAttempt } from './attempt-limit';
import { getDb, withTransaction } from './db';
import { notifyUser } from './notifications';
import { verifyPin } from './pin';
import { formatBalance } from './money';
import { DAY_MS } from './time';
import type { Role } from './types';

export type DeletionResult = { ok: true } | { ok: false; message: string };

type Account = { id: string; name: string; phone: string; pin_hash: string; role: string; operator_id: string | null };

/**
 * Money that must be settled by a person before the account can go.
 * Simulated wallet balances are not money, so only confirmed provider
 * collections and unfinished payouts count.
 */
async function moneyBlocker(account: Account): Promise<string | null> {
  const db = await getDb();
  if (account.role === 'passenger') {
    const row = await db.get<{ confirmed: boolean; balance: string }>(`SELECT
      EXISTS (SELECT 1 FROM payment_collections c JOIN payment_collection_postings p ON p.collection_id = c.id WHERE c.rider_id = ?) AS confirmed,
      (SELECT COALESCE(SUM(amount_ngwee), 0) FROM wallet_transactions WHERE user_id = ?) AS balance`, account.id, account.id);
    if (row?.confirmed && Number(row.balance) > 0) {
      return `You still have ${formatBalance(Number(row.balance))} in your wallet. Ask for a refund before you delete your account.`;
    }
    return null;
  }
  if (account.role === 'operator' || account.role === 'owner') {
    const row = await db.get<{ id: string }>("SELECT id FROM payouts WHERE owner_id = ? AND status = 'reserved' LIMIT 1", account.id);
    if (row) return 'A payout is still being processed. Try again when it has finished.';
  }
  return null;
}

/**
 * Deletes the signed-in account. The caller supplies the user ID from the
 * session, never from the request. Fare, wallet and payout records stay for
 * accounting, but no longer carry the person's name, phone or messages.
 */
export async function deleteAccount(userId: string, role: Role, pin: string, confirmation: string): Promise<DeletionResult> {
  if (confirmation.trim().toUpperCase() !== 'DELETE') return { ok: false, message: 'Type DELETE to confirm.' };
  if (!/^\d{6}$/.test(pin)) return { ok: false, message: 'Enter your six-digit PIN.' };
  if (!await allowAttempt(`account-delete:${userId}`, 5, 60_000)) {
    return { ok: false, message: 'Too many tries. Wait a minute, then try again.' };
  }
  return withTransaction(async () => {
    const db = await getDb();
    const owner = await db.get<{ operator_id: string | null }>('SELECT operator_id FROM users WHERE id = ?', userId);
    const fleetId = role === 'operator' ? userId : owner?.operator_id;
    // Same lock as bus assignment and conductor termination, taken first.
    if (fleetId) await db.run('SELECT pg_advisory_xact_lock(hashtextextended(?, 0))', `fleet-assignment:${fleetId}`);
    const account = await db.get<Account>('SELECT id, name, phone, pin_hash, role, operator_id FROM users WHERE id = ? AND deleted_at IS NULL FOR UPDATE', userId);
    if (!account || (account.role === 'owner' ? 'operator' : account.role) !== role) return { ok: false as const, message: 'Sign in again.' };
    if (!verifyPin(pin, account.pin_hash)) return { ok: false as const, message: 'That PIN is wrong.' };
    const blocker = await moneyBlocker(account);
    if (blocker) return { ok: false as const, message: blocker };

    const now = Date.now();
    if (role === 'passenger') await erasePassenger(account, now);
    if (role === 'conductor') await eraseConductor(account, now);
    if (role === 'operator') await closeFleet(account, now);

    // Every role: sign-in material, messages and contact details.
    for (const table of ['sessions', 'pin_resets', 'operator_verifications', 'notifications']) {
      await db.run(`DELETE FROM ${table} WHERE user_id = ?`, userId);
    }
    await db.run('DELETE FROM sms_messages WHERE to_phone = ?', account.phone);
    await db.run('DELETE FROM login_limits WHERE key IN (?, ?)', `pin:${account.phone}`, `pin-change:${userId}`);
    await db.run("UPDATE support_messages SET body = 'Message deleted' WHERE author_id = ?", userId);
    await db.run(`UPDATE users SET name = 'Deleted user', short_name = 'Deleted user', initials = '–',
      phone = ?, pin_hash = 'deleted', payout_phone = NULL, payout_network = NULL,
      conductor_closes_at = LEAST(COALESCE(conductor_closes_at, ?), ?), deleted_at = ? WHERE id = ?`,
    `deleted:${userId}`, now, now, now, userId);
    return { ok: true as const };
  });
}

async function erasePassenger(account: Account, now: number) {
  const db = await getDb();
  await db.run("UPDATE rides SET status = 'void' WHERE passenger_id = ? AND status = 'pending'", account.id);
  await db.run("UPDATE rides SET passenger_label = 'Deleted rider' WHERE passenger_id = ?", account.id);
  await db.run(`DELETE FROM sms_messages WHERE lost_item_id IN (SELECT id FROM lost_items WHERE passenger_id = ?)`, account.id);
  await db.run(`UPDATE lost_items SET description = 'Deleted', photo_data = NULL, pickup_code = NULL, notify_sms = FALSE,
    status = 'closed', closed_at = COALESCE(closed_at, ?) WHERE passenger_id = ?`, now, account.id);
  await db.run("UPDATE support_tickets SET subject = 'Deleted', body = 'Message deleted', status = 'closed' WHERE user_id = ?", account.id);
}

async function eraseConductor(account: Account, now: number) {
  const db = await getDb();
  await db.run('UPDATE shifts SET ended_at = LEAST(expires_at, ?) WHERE conductor_id = ? AND ended_at IS NULL', now, account.id);
  await db.run('UPDATE buses SET conductor_id = NULL WHERE conductor_id = ?', account.id);
  await db.run('DELETE FROM assignments WHERE conductor_id = ?', account.id);
  // Payment amounts stay in the operator's books; the wallet number does not.
  await db.run('UPDATE conductor_payouts SET destination = NULL WHERE conductor_id = ?', account.id);
  if (account.operator_id) {
    await notifyUser(account.operator_id, 'Conductor account deleted', `${account.name} deleted their Twende account. Assign another conductor to their bus.`, '/business/desk/conductors');
  }
}

async function closeFleet(account: Account, now: number) {
  const db = await getDb();
  const conductors = await db.all<{ id: string }>(
    "SELECT id FROM users WHERE operator_id = ? AND role = 'conductor' AND deleted_at IS NULL", account.id);
  await db.run(`UPDATE shifts SET ended_at = LEAST(expires_at, ?) WHERE ended_at IS NULL
    AND bus_id IN (SELECT id FROM buses WHERE owner_id = ?)`, now, account.id);
  await db.run('DELETE FROM assignments WHERE bus_id IN (SELECT id FROM buses WHERE owner_id = ?)', account.id);
  for (const table of ['bus_locations', 'bus_latest']) {
    await db.run(`DELETE FROM ${table} WHERE bus_id IN (SELECT id FROM buses WHERE owner_id = ?)`, account.id);
  }
  await db.run("UPDATE buses SET status = 'offline', conductor_id = NULL, plate = 'Removed' WHERE owner_id = ?", account.id);
  await db.run('DELETE FROM route_fares WHERE owner_id = ?', account.id);
  await db.run("UPDATE companies SET name = 'Closed operator' WHERE operator_id = ?", account.id);
  await db.run("UPDATE support_tickets SET status = 'closed' WHERE company_id IN (SELECT id FROM companies WHERE operator_id = ?)", account.id);
  await db.run("UPDATE payouts SET destination = 'Removed' WHERE owner_id = ?", account.id);
  // Conductors get the same 24 hours to review their records as a termination.
  await db.run(`UPDATE users SET conductor_closes_at = LEAST(COALESCE(conductor_closes_at, ?), ?)
    WHERE operator_id = ? AND role = 'conductor' AND deleted_at IS NULL`, now + DAY_MS, now + DAY_MS, account.id);
  for (const conductor of conductors) {
    await notifyUser(conductor.id, 'Your operator closed their account', 'You have 24 hours to review your account and payout history.', '/business/drive/earnings');
  }
}
