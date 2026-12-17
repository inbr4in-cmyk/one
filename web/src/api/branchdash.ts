import { download, http, qs } from './http'
import type { MdCard, MdList } from './methodist'

/** Branch admin's dashboard (owner's ТЗ, 17.12.2026). The lists have the same shape as the methodist's. */
export interface BdSettings {
  rows: string[]; money_week: Record<string, number>; workdays: number; lead_red_hours: number; attendance_hours: number
  pay_window_days: number; streak_limit: number; absence_limit: number; wait_days: number; tests_days: number
}
export interface BdFilters { branch_id?: number | null; from?: string; to?: string; week?: string }
export interface BdData {
  period: { from: string; to: string }
  settings: BdSettings
  cards: MdCard[]
  plan: { week: string; week_end: string; pct: number | null }
  students: { total: number; active: number; new: number; frozen: number; left: number; waiting: number; long_wait: number; frozen_late: number; delta: { new: number; left: number } }
  crm: { in: number; done: number; booked: number; unprocessed: number; late: number; conv_done: number | null; conv_booked: number | null }
  attendance: { unmarked: number }
  today: { trials: number; came: number; buy: number; bought: number; pending: number; missed: number }
  tasks: { overdue: number }
  payments: { soon: number; debtors: number; debt_sum: number }
  absences: { count: number; not_contacted: number; streak: number; month: string }
  tests: { count: number; soon: number }
  lists: Record<string, MdList>
  metrics: Record<string, string>
  branches: { id: number; name: string }[]
  can_edit: boolean
  can_settings: boolean
}
const q = (f: BdFilters) => qs(f as Record<string, string | number | null | undefined>)
/** «Пропуски больше 3» → a student: the month's missed lessons and all his tasks with the reason (owner, 17.12.2026) */
export interface BdAbsTask { id: number; title: string; description: string | null; absence: boolean; created: string; due: string | null; status: string; done: boolean; responsible: string; reason: string | null; comments: { at: string; author: string; text: string }[]; link: string }
export interface BdAbsences { student: { id: number; name: string }; month: string; misses: { at: string; group: string | null; excused: boolean; reason: string | null }[]; excused: number; tasks: BdAbsTask[] }
export const branchDashApi = {
  absences: (studentId: number, month?: string) => http.get<BdAbsences>(`/branch-dashboard/students/${studentId}/absences${qs({ month })}`, { silent: true }),
  get: (f: BdFilters) => http.get<BdData>(`/branch-dashboard${q(f)}`),
  exportList: (list: string, f: BdFilters) => download(`/branch-dashboard/export${qs({ ...(f as Record<string, string | number | null | undefined>), list })}`, `branch-${list}.xlsx`),
  mark: (body: { kind: 'absence' | 'pay'; student_id: number; ref: string; contacted: boolean; comment?: string | null }) =>
    http.put<{ status: string }>('/branch-dashboard/marks', body, { silent: true }),
  settings: (body: BdSettings) => http.put<BdSettings>('/branch-dashboard/settings', body, { silent: true }),
}
