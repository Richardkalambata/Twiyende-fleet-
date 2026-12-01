/**
 * Native clients must never mistake the existing demo wallet for live money.
 * There is currently no live collection adapter, authenticated callback-to-wallet
 * posting, trusted per-fare funding provenance, or real payout settlement.
 * Environment variables are not evidence that those integrations exist.
 */
export function nativePaymentCapability() {
  return {
    mode: 'unavailable' as const,
    available: false,
    canVerifyTickets: false,
    liveProviderReady: false,
    reasonCode: 'LIVE_PAYMENTS_NOT_CONFIGURED' as const,
    message: 'Live fare payments and paid-ticket verification are not available yet.',
  };
}
