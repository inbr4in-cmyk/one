import { download, http, qs } from './http'

/** Methodist dashboard (owner's ТЗ, 15.12.2026): every number is a list sent with it. */
export interface MdCol { key: string; title: string }
export type MdRow = Record<string, unknown> & { _id?: number; _link?: string; _red?: boolean; _yellow?: boolean; _ref?: string; _task?: boolean; _mark?: Record<string, unknown> }
export interface MdList { title: string; cols: MdCol[]; rows: MdRow[] }
export interface MdCard { key: string; title: string; value: number | string; sub: string; color: 'green' | 'yellow' | 'red'; list: string }
export interface MdSettings {
  attendance_hours: number; tests_days: number; results_days: number; absence_limit: number; plan_late: number; plan_far: number
  plan_ahead: number; wait_days: number; feedback_red_day: number; feedback_age_min: number; feedback_age_max: number
}
export interface MdFilters { branch_id?: number | null; from?: string; to?: string; teacher_id?: number | null; level_id?: number | null; group_id?: number | null }
export interface MdData {
  period: { from: string; to: string }
  settings: MdSettings
  cards: MdCard[]
  tasks: { open: number; overdue: number }
  students: { total: number; active: number; new: number; frozen: number; left: number; waiting: number; long_wait: number; delta: { new: number; left: number }; by: Record<string, [string, number][]> }
  attendance: { unmarked: number }
  plan: { ok: number; late: number; far: number; ahead: number; nodata: number }
  tests: { soon: number; not_loaded: number; missing: number }
  low: { open: number; no_decision: number }
  absences: { count: number; not_contacted: number; month: string }
  feedback: { total: number; given: number; pct: number; month: string; no_age: number; red: boolean }
  lists: Record<string, MdList>
  decisions: Record<string, string>
  mark_statuses: Record<string, string>
  can_edit: boolean
}
export interface MarkIn { kind: 'absence' | 'low'; student_id: number; ref: string; contacted?: boolean; decision?: string | null; due_on?: string | null; status?: string | null; comment?: string | null }
export interface ParentFeedback { id: number; given_on: string; method: 'call' | 'whatsapp' | 'meeting'; method_title: string; text: string; teacher: string | null }

const q = (f: MdFilters) => qs(f as Record<string, string | number | null | undefined>)
export const methodistApi = {
  dashboard: (f: MdFilters) => http.get<MdData>(`/methodist/dashboard${q(f)}`),
  exportList: (list: string, f: MdFilters) => download(`/methodist/export${qs({ ...(f as Record<string, string | number | null | undefined>), list })}`, `methodist-${list}.xlsx`),
  mark: (body: MarkIn) => http.put<{ status: string }>('/methodist/marks', body, { silent: true }),
  settings: (body: MdSettings) => http.put<MdSettings>('/methodist/settings', body, { silent: true }),
  feedback: (studentId: number) => http.get<{ items: ParentFeedback[]; can_add: boolean }>(`/students/${studentId}/parent-feedback`),
  addFeedback: (studentId: number, body: { given_on: string; method: string; text: string }) =>
    http.post<ParentFeedback>(`/students/${studentId}/parent-feedback`, body, { silent: true }),
}
