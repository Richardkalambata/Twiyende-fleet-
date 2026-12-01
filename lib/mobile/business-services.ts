import { getCurrentUser } from '../auth';
import { assignConductor, getBalance, getFareBusOption, getReceipt, listConductors, listOwnerBuses } from '../service';
import { createMobileBusinessHandlers } from './business';

export const mobileBusinessHandlers = createMobileBusinessHandlers({
  getCurrentUser, assignConductor, getBalance, getFareBusOption, getReceipt, listConductors, listOwnerBuses,
});
