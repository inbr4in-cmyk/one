import { http } from './http'
import type { MdCard, MdList } from './methodist'

/** A sales manager's own tasks on «Дашборд» (owner, 18.12.2026). */
export interface SalesDash { cards: MdCard[]; lists: Record<string, MdList>; counts: Record<string, number> }
export const salesDashApi = {
  get: () => http.get<SalesDash>('/sales-dashboard', { silent: true }),
  teacher: () => http.get<SalesDash>('/teacher-dashboard', { silent: true }),
}
