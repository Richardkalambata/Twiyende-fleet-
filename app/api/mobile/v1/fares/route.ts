import { mobileBusinessHandlers } from '@/lib/mobile/business-services';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

export const GET = mobileBusinessHandlers.faresGET;
export const POST = mobileBusinessHandlers.faresPOST;
