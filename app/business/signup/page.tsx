import { connection } from 'next/server';
import Link from 'next/link';
import BusinessSignup from '@/components/operator-signup';

export default async function OperatorRegistration() {
  await connection();
  if (process.env.TWENDE_ENV !== 'production') return <BusinessSignup />;
  return (
    <main id="main" className="mx-auto max-w-lg px-5 py-12">
      <h1 className="text-3xl font-bold">Register a fleet</h1>
      <p className="my-5">Twende approves new operator accounts before you can add buses or conductors. Contact us to register your company.</p>
      <a href="https://modernmindsettechnologies.com/" className="block font-bold underline">Contact Twende</a>
      <Link href="/business/login" className="mt-6 block underline">Back to operator sign in</Link>
    </main>
  );
}
