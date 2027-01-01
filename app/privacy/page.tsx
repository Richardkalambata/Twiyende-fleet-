import { SiteFooter, SiteHeader } from '@/components/marketing/chrome';

export const metadata = { title: 'Privacy' };

const SECTIONS: Array<[string, string, string[]]> = [
  ['What we store', 'data', [
    'Your name, phone number and a scrambled (hashed) copy of your PIN.',
    'Rides, fare codes, wallet entries, support messages, and lost-item reports with any photo you add.',
    'For operators and conductors: company, buses, number plates, shifts, assignments, payout numbers and payout records.',
    'Sign-in cookies. We do not use advertising or tracking cookies.',
  ]],
  ['Location', 'location', [
    'Riders: if you allow it, your location is used on your phone to show where you are on the map. It is not sent to or stored by Twende.',
    'Conductors: after you start a shift, the location of your assigned bus is sent to Twende while the app is open, so riders and your operator can see the bus. Sharing stops when you end the shift, sign out or leave the app. Twende does not ask for location in the background.',
    'Bus location history is deleted after 7 days. The last known position of a bus is kept until a newer one replaces it or the operator deletes their account.',
  ]],
  ['Camera and photos', 'camera', [
    'The camera reads a bus QR code on your phone. Scans are not stored. A lost-item photo is stored only if you attach one.',
  ]],
  ['Who receives data', 'sharing', [
    'Your operator sees fares, support messages and lost-item reports for its own buses. Conductors see what they need to check a fare or return an item.',
    'Service providers: Cloudflare (hosting), our database host, Twilio (only to text a sign-in or PIN code, where turned on), and OpenFreeMap or OpenStreetMap (map images, which receive your internet address).',
    'We do not sell your data.',
  ]],
  ['Delete your account', 'deletion', [
    'In the app or website: riders open Profile, conductors open Profile, and operators open Settings. Choose Delete account, enter your PIN and type DELETE. It happens immediately and signs you out everywhere.',
    'Deleted: name, phone number, PIN, messages, lost-item reports and photos, payout numbers, notifications and, for operators, the company name, number plates and bus locations.',
    'Kept without your name: fare, wallet and payout amounts and dates, for as long as tax, accounting or dispute rules require.',
    'If money is still owed to you or a payout is in progress, finish that first. The app tells you if this applies.',
  ]],
];

export default function PrivacyPage() {
  return (
    <div className="min-h-dvh bg-[#F4F6FB] text-[#0B1B3B]">
      <div className="relative h-16 bg-[#0B1B3B] md:h-20"><SiteHeader /></div>
      <main className="mx-auto max-w-[720px] px-5 py-12">
        <h1 className="text-[40px] font-extrabold tracking-[-0.04em]">Privacy</h1>
        <p className="mt-2 text-[14px] text-[#5C6578]">Updated 26 December 2026. Covers the Twende and Twende Fleet apps and website, run by Modern Mindset Technologies Limited.</p>
        {SECTIONS.map(([title, id, items]) => (
          <section key={id} id={id} className="mt-8 scroll-mt-24">
            <h2 className="text-[22px] font-extrabold">{title}</h2>
            <ul className="mt-2 list-disc space-y-2 pl-5 text-[16px] leading-7 text-[#3E4A63]">
              {items.map((item) => <li key={item}>{item}</li>)}
            </ul>
          </section>
        ))}
        <p className="mt-8 text-[16px]">Questions: <a className="font-semibold text-[#184BDE] underline" href="https://modernmindsettechnologies.com">modernmindsettechnologies.com</a></p>
      </main>
      <SiteFooter />
    </div>
  );
}
