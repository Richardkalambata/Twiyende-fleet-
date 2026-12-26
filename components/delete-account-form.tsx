'use client';

import Link from 'next/link';
import { useActionState } from 'react';
import { deleteAccountAction } from '@/lib/actions';
import type { Fail, Role } from '@/lib/types';
import { PinField } from './pin-field';

const REMOVED: Record<Role, string> = {
  passenger: 'Your name, phone number, PIN, messages, lost-item reports and photos.',
  conductor: 'Your name, phone number, PIN, payout number and bus assignments. Your operator is told.',
  operator: 'Your name, phone number, PIN, company name, payout number, number plates and bus locations. Your buses go offline and your conductors lose access after 24 hours.',
};

export function DeleteAccountForm({ role }: { role: Role }) {
  const [state, action, pending] = useActionState(deleteAccountAction.bind(null, role), null as Fail | null);
  return (
    <details className="rounded-2xl bg-white p-4 text-[#0B1B3B] shadow-[0_8px_24px_rgba(11,27,59,0.06)]">
      <summary className="flex min-h-11 cursor-pointer items-center text-[15px] font-semibold text-[#9C2929]">Delete account</summary>
      <form action={action} className="mt-2 space-y-3 text-[14px] leading-6">
        <p>This cannot be undone, and you will be signed out everywhere.</p>
        <p><strong>Deleted now:</strong> {REMOVED[role]}</p>
        <p><strong>Kept without your name:</strong> fare, wallet and payout records needed for accounting. <Link href="/privacy#deletion" className="font-semibold text-[#184BDE] underline">Read more</Link></p>
        <PinField name="pin" label="Your PIN" required autoComplete="current-password"
          className="mt-1 min-h-11 w-full rounded-xl border border-[#D5DCE8] bg-white px-3 text-[16px]" />
        <label className="block">Type DELETE to confirm
          <input name="confirm" required autoComplete="off" autoCapitalize="characters" spellCheck={false}
            className="mt-1 h-11 w-full rounded-xl border border-[#D5DCE8] bg-white px-3 text-[16px]" />
        </label>
        {state?.message ? <p role="alert" className="font-semibold text-[#9C2929]">{state.message}</p> : null}
        <button disabled={pending} className="press h-12 w-full rounded-xl bg-[#9C2929] text-[15px] font-bold text-white">
          {pending ? 'Deleting…' : 'Delete my account'}
        </button>
      </form>
    </details>
  );
}
