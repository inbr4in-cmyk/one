import { http, qs } from './http'

export type PeriodStatus = 'draft' | 'approved' | 'paid'

export interface PayrollPerson {
  user_id: number
  full_name: string
  position: string | null
  pay_scheme: 'rates' | 'salary' | 'both' | null
  by_kind: Record<string, { title: string; amount: number; count: number }>
  total: number
  rates_total: number
  salary_total: number
  /** handed out for the month, and what is left (below zero = the person's debt) */
  paid?: number
  left?: number
}

export interface PayrollSheet {
  period: string
  /** Filled only when a branch is asked for: { [branch_id]: status } */
  status: Record<string, PeriodStatus>
  people: PayrollPerson[]
  total: number
}

export interface Accrual {
  id: number
  user_id: number
  branch_id: number | null
  period: string
  kind: string
  amount: number
  description: string
  ref_type: string | null
  ref_id: number | null
  created_by: number | null
  created_at: string
}

export interface PayLine { key: string; title: string; count: number; amount: number }
export interface PayBreakdown { lessons: PayLine[]; lessons_total: number; lessons_count: number; kpi: PayLine; other: PayLine[]; total: number }

export interface AdjustIn {
  user_id: number
  branch_id: number
  kind: 'bonus' | 'deduction' | 'tax' | 'salary'
  amount: number
  description: string
  period?: string
}

export interface SettlePart { part: 'salary' | 'rate' | 'kpi' | 'bonus' | 'deduction' | 'tax' | 'carry'; title: string; accrued: number; paid: number; left: number; note: string | null }
export interface PayoutBatch { id: number; period: string; paid_on: string; note: string | null; total: number; lines: { part: string; title: string; amount: number }[] }
export interface Settlement { user_id: number; full_name: string; position: string | null; period: string; parts: SettlePart[]; balance: number; payouts: PayoutBatch[] }
export interface PayoutIn {
  user_id: number
  branch_id: number
  period: string
  paid_on?: string | null
  lines: { part: string; amount: number }[]
  bonus?: { amount: number; note: string } | null
  fine?: { amount: number; note: string } | null
  tax?: { amount: number; note: string | null } | null
}

export type DayStatus = 'work' | 'off' | 'sick' | 'vacation' | 'absent'
export interface TimesheetPerson {
  user_id: number
  full_name: string
  position: string | null
  pay_scheme: 'rates' | 'salary' | 'both' | null
  salary: number | null
  days: Record<string, DayStatus>
  worked: number
  amount: number | null
}
export interface Timesheet { period: string; branch_id: number; norm: number; workdays: number[]; locked: boolean; can_edit: boolean; people: TimesheetPerson[] }

export interface PayPersonLesson { lesson_id: number; day: number; date: string; time: string; amount: number; base: number; kpi: number; note: string }
export interface PayPersonGroup { key: string; group_id: number | null; name: string; kind: string; count: number; amount: number; base: number; kpi: number; bonus?: number; bonus_note?: string | null; lessons: PayPersonLesson[]; final?: number; finals?: PayFinal[] }
export interface PayFinal { day: number | null; date: string; amount: number; student: string; student_id: number; score: string; group: string | null }
export interface PayPerson {
  user: { id: number; full_name: string; position: string | null; pay_scheme: string | null }
  period: string
  veiled?: boolean
  days: number
  groups: PayPersonGroup[]
  lessons_total: number
  rate_total: number
  kpi_total: number
  lessons_count: number
  other: { id: number; kind: string; title: string; amount: number; description: string; created_at: string }[]
  other_total: number
  finals?: PayFinal[]
  final_total?: number
  total: number
  paid: number
  left: number
  payouts: PayoutBatch[]
}

export interface FaceLesson {
  lesson_id: number
  day: string
  starts: string
  group: string
  came: string | null
  /** late: came after the start (lesson unpaid) · fine: 1–5 min before · close: under 15 min · check: an hour late, likely no pass · none: no pass that day */
  kind: 'late' | 'fine' | 'close' | 'check' | 'none'
  minutes: number | null
  pay: number
  applied: boolean
}
export interface FacePerson {
  person_id: number
  device_id: string
  name: string
  user_id: number | null
  user_name: string | null
  days: number
  new_days: number
  late: number
  late_lost: number
  fines: number
  fine_sum: number
  no_pass: number
  check: number
  lessons: FaceLesson[]
}
export interface FaceReport {
  period: string
  fine: number
  events: number
  locked: boolean
  todo: number
  people: FacePerson[]
  staff: { id: number; full_name: string }[]
}

/** «Мой заработок» (owner, 17.12.2026): each day of the month and what it brought */
export interface EarnItem { kind: string; title: string; description: string; amount: number; group: 'salary' | 'bonus' | 'fine'; link: string | null }
export interface EarnDay { day: string; total: number; kinds: string[]; items: EarnItem[]; salary?: number; bonus?: number; fine?: number }
export interface EarnCalendar {
  period: string; user: { id: number; full_name: string }; veiled: boolean; days: EarnDay[]; undated: EarnItem[]
  totals: { total?: number; salary?: number; bonus?: number; fine?: number; best_day?: string | null; best?: number }
  by_kind: { kind: string; title: string; count: number; amount: number }[]
}

export const payrollApi = {
  calendar: (p: { period: string; user_id?: number }) => http.get<EarnCalendar>(`/payroll/calendar${qs(p)}`, { silent: true }),
  faceReport: (period: string, branch_id: number) => http.get<FaceReport>(`/payroll/face-id${qs({ period, branch_id })}`, { silent: true }),
  faceUpload: (branch_id: number, file: File) => {
    const fd = new FormData()
    fd.append('branch_id', String(branch_id))
    fd.append('file', file)
    return http.post<{ events: number; added: number; from: string; to: string; period: string; unmatched: number }>('/payroll/face-id', fd, { silent: true })
  },
  facePerson: (id: number, user_id: number | null) => http.put<{ ok: boolean }>(`/payroll/face-id/people/${id}`, { user_id }, { silent: true }),
  faceApply: (branch_id: number, period: string) =>
    http.post<{ late: number; fines: number; days: number; undone: number }>('/payroll/face-id/apply', { branch_id, period }, { silent: true }),
  timesheet: (period: string, branch_id: number) => http.get<Timesheet>(`/payroll/timesheet${qs({ period, branch_id })}`),
  setDays: (body: { user_id: number; branch_id: number; days: string[]; status: DayStatus | null }) =>
    http.put<{ ok: boolean }>('/payroll/timesheet', body, { silent: true }),
  sheet: (p: { period: string; branch_id?: number | null }) => http.get<PayrollSheet>(`/payroll${qs(p)}`),
  accruals: (p: { period: string; user_id?: number; branch_id?: number | null }) => http.get<Accrual[]>(`/payroll/accruals${qs(p)}`),
  settlement: (p: { user_id: number; branch_id: number; period: string }) => http.get<Settlement>(`/payroll/settlement${qs(p)}`, { silent: true }),
  payOut: (body: PayoutIn) => http.post<Settlement>('/payroll/payouts', body, { silent: true }),
  cancelPayout: (id: number) => http.post<{ ok: boolean }>(`/payroll/payouts/${id}/cancel`, {}, { silent: true }),
  my: (period: string) => http.get<{ period: string; total: number; rates_total: number; salary_total: number; paid?: number; payouts?: PayoutBatch[]; items: Accrual[]; breakdown?: PayBreakdown }>(`/payroll/my${qs({ period })}`),
  person: (p: { period: string; user_id: number; branch_id?: number | null }) => http.get<PayPerson>(`/payroll/person${qs(p)}`, { silent: true }),
  breakdown: (p: { period: string; user_id: number; branch_id?: number | null }) => http.get<PayBreakdown>(`/payroll/breakdown${qs(p)}`, { silent: true }),
  adjust: (body: AdjustIn) => http.post<Accrual>('/payroll/adjust', body, { silent: true }),
  approve: (period: string, branch_id: number) => http.post<{ status: PeriodStatus; total: number }>('/payroll/periods/approve', { period, branch_id }, { silent: true }),
  paid: (period: string, branch_id: number) => http.post<{ status: PeriodStatus }>('/payroll/periods/paid', { period, branch_id }, { silent: true }),
}
