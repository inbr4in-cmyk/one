import { http, qs } from './http'

export const PLAN_METRICS = ['leads', 'trial_booked', 'trial_visited', 'sales'] as const
export type PlanMetric = (typeof PLAN_METRICS)[number]
export type Nums = Record<PlanMetric, number>
/** fact also has «returned»: former students who came back and paid (no plan of its own) */
export type Facts = Nums & { returned?: number }
export interface PlanWeek {
  branch_id: number; branch: string; week_start: string; week_end: string; current: boolean
  source: 'norm' | 'manual' | 'import' | null; comment: string | null
  plan: Nums; fact: Facts | null; percent: Record<PlanMetric, number | null> | null; plan_today: Nums | null
  students_target: number | null; students: number | null; sales_manager: string | null; office_manager: string | null
}
export interface PlanWeeks { date_from: string; date_to: string; today: string; weeks: PlanWeek[]; branches: { id: number; name: string }[]; can_edit: boolean }
export interface PlanMonth {
  month?: string; branch_id?: number; branch?: string; plan: Nums; fact: Facts; percent: Record<PlanMetric, number | null>
  students_target?: number | null; students?: number | null
}
export interface PlanMonthly { months: PlanMonth[]; total: PlanMonth }
export interface PlanNorm extends Nums { id: number; branch_id: number; branch: string; valid_from: string; current: boolean; sales_manager: string | null; office_manager: string | null }
export interface PlanImport { rows: number; added: number; changed: number; same: number; errors: string[]; saved: boolean }
export interface PlanTile { branch_id: number; branch: string; leads_only?: boolean; sales?: TileNum; leads: TileNum; trial_booked?: TileNum; trial_visited?: TileNum }
interface TileNum { plan: number; fact: number; percent: number | null; plan_today: number }
export interface PlanFilter { branch_id?: number | null; date_from?: string; date_to?: string }

export const planApi = {
  weeks: (f: PlanFilter) => http.get<PlanWeeks>(`/plans${qs({ ...f })}`),
  monthly: (f: PlanFilter) => http.get<PlanMonthly>(`/plans/monthly${qs({ ...f })}`),
  norm: () => http.get<PlanNorm[]>('/plans/norm'),
  saveNorm: (body: Nums & { branch_id: number; valid_from: string }) => http.put<{ id: number }>('/plans/norm', body, { silent: true }),
  saveWeek: (body: Partial<Nums> & { branch_id: number; week_start: string; students_target?: number | null; comment?: string | null }) =>
    http.patch<{ id: number }>('/plans/week', body, { silent: true }),
  importCsv: (file: File, commit: boolean) => {
    const fd = new FormData()
    fd.append('file', file)
    return http.post<PlanImport>(`/plans/import${qs({ commit })}`, fd, { silent: true })
  },
  tile: () => http.get<PlanTile[]>('/plans/tile'),
}
