/** One honest description of what payments do in this deployment. */
export function paymentNotice(): string {
  return process.env.TWENDE_ENV === 'production'
    ? 'Payments and top-ups are not available yet. No money is taken.'
    : 'Test version: top-ups and payouts are simulated. No money is taken.';
}
