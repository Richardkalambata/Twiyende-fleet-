import { mobileBusinessHandlers } from '@/lib/mobile/business-services';

export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

export const GET = mobileBusinessHandlers.assignmentsGET;
export const PATCH = mobileBusinessHandlers.assignmentsPATCH;
