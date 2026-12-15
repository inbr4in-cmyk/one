import { download, http, qs } from './http'
import type { Page } from './org'

/** GET /dashboard — money fields only come back to users who may see finance or payments. */
export interface Dashboard {
  period: string
  revenue_today?: number
  revenue_month?: number
  revenue_trend?: { period: string; revenue: number }[]
  sales_month?: number
  students_active: number
  students_left?: number
  students_waiting?: number
  students_frozen?: number
  left_month?: number
  debtors: number
  low_balance: number
  lessons_today: number
  attendance_rate: number | null
  leads_month?: number
  conversion?: number | null
  leads_by_source?: Record<string, number>
}

export interface Ratings {
  period: string
  teachers: { user_id: number; full_name: string | null; lessons: number; marks: number; attendance_rate: number | null; avg_students: number }[]
  sales: { user_id: number; full_name: string | null; trial_visit?: number; sale?: number; return?: number; trial_retention?: number }[]
}

export interface PnlRow {
  branch_id: number
  branch: string
  revenue: Record<string, number>
  /** All payments taken, before refunds */
  receipts: number
  /** Revenue per category with that category's refunds taken off */
  net_by_category: Record<string, number>
  refunds: number
  net_revenue: number
  expenses: Record<string, number>
  payroll: number
  total_expenses: number
  profit: number
  margin: number | null
}

export interface Pnl {
  period: string
  date_from: string | null
  date_to: string | null
  branches: PnlRow[]
  total: { receipts: number; refunds: number; net_revenue: number; payroll: number; total_expenses: number; profit: number; margin: number | null }
}

export interface ExpenseCategory {
  id: number
  code: string
  name: string
}

export interface Expense {
  id: number
  branch_id: number | null
  category_id: number
  amount: number
  spent_on: string
  note: string | null
  receipt_url: string | null
  recurring: boolean
  recurring_day: number | null
  /** Set for expenses the system writes (book purchases, shop): edited in their own section */
  source_ref: string | null
  created_by: number | null
}

export interface ExpenseIn {
  branch_id: number | null
  category_id: number
  amount: number
  spent_on: string
  note?: string | null
  recurring?: boolean
  recurring_day?: number | null
}

type BranchQ = { branch_id?: number | null }

export interface DayLead { id: number; full_name: string; phone: string | null; source: string; stage: string | null; manager: string | null; branch_id: number | null; lost_kind?: string | null; lost_reason?: string | null }
export interface DayReport {
  day: string
  leads?: Record<'new' | 'contacted' | 'trial' | 'trial_done' | 'paid' | 'lost' | 'stale', { count: number; items: DayLead[] }>
  /** Leads created in the period: paid / (all − unqualified refusals) */
  conversion?: { percent: number; paid: number; base: number; unqualified: { count: number; items: DayLead[] }; qualified: { count: number; items: DayLead[] } }
  debtors: { count: number; items: { id: number; full_name: string; lessons_left: number; branch_id: number }[] }
  /** Former students (left / finished) who came back and paid in the period: apart from new sales */
  returned?: { count: number; sum: number; items: { id: number; full_name: string; amount: number }[] }
  /** Leads created in the period, by source */
  sources?: Record<string, number>
  /** Left / on pause in the period; waiting for a group is the picture as of now */
  gone?: Record<'left' | 'frozen' | 'waiting', number>
  /** Studying now; cards opened in the period (not the imported ones) */
  students?: { active: number; new: { count: number; items: { id: number; full_name: string; branch_id: number; created_on: string }[] } }
  /** Lessons of the period that are over and still without attendance, by the teacher who led them */
  unmarked?: { count: number; items: { id: number; full_name: string; lessons: { id: number; group: string | null; starts_at: string; branch_id: number }[] }[] }
  /** Open tasks past their term as of now, by assignee */
  overdue?: { count: number; items: { id: number; full_name: string; tasks: { id: number; title: string; due_at: string; lead_id: number | null }[] }[] }
  payers?: { count: number; total: number; items: { id: number; full_name: string; amount: number; course: number; book: number; other: number; lessons_left: number; branch_id: number }[] }
}

export interface GoneStudent { id: number; full_name: string; branch_id: number; came: string | null; left: string | null; months: number | null; teachers: string[]; reason: string | null; since?: string | null; until: string | null }

export interface CashBlock {
  branch_id: number | null; branch: string; opening: number; in: number; refunds: number; out: number; closing: number
  in_by_method: Record<string, number>; in_by_category: Record<string, number>; in_split: { pay: number; book: number; other: number }; out_by_category: Record<string, number>
}
export interface Cashflow { date_from: string; date_to: string; branches: CashBlock[]; total: Omit<CashBlock, 'branch_id' | 'branch'> }
export interface TurnRow { name: string; opening: number; debit: number; credit: number; closing: number; student_id?: number; user_id?: number; branch?: string | null; position?: string | null }
type TurnTotal = Pick<TurnRow, 'opening' | 'debit' | 'credit' | 'closing'>
export interface Turnover {
  period: string; money: TurnRow[]; staff: TurnRow[]; students: TurnRow[]; money_total: TurnTotal; staff_total: TurnTotal; students_total: TurnTotal
  debtors: number; debt_lessons: number
}
type SpanQ = BranchQ & { period: string; date_from?: string | null; date_to?: string | null }

export const financeApi = {
  cashflow: (p: SpanQ) => http.get<Cashflow>(`/finance/cashflow${qs(p)}`),
  turnover: (p: BranchQ & { period: string }) => http.get<Turnover>(`/finance/turnover${qs(p)}`),
  exportCashflow: (p: SpanQ) => download(`/finance/export/cashflow.xlsx${qs(p)}`, `cashflow-${p.period}.xlsx`),
  exportTurnover: (p: BranchQ & { period: string }) => download(`/finance/export/turnover.xlsx${qs(p)}`, `turnover-${p.period}.xlsx`),
  students: (p: { branch_id?: number | null; status: 'left' | 'frozen' | 'waiting'; day?: string; month?: string }) => http.get<GoneStudent[]>(`/dashboard/students${qs(p)}`),
  day: (p: { branch_id?: number | null; day?: string; month?: string }) => http.get<DayReport>(`/dashboard/day${qs(p)}`, { silent: true }),
  norm: (p: { month: string; branch_id?: number | null }) => http.get<NormTable>(`/dashboard/norm${qs(p)}`, { silent: true }),
  dashboard: (p: BranchQ & { period?: string } = {}) => http.get<Dashboard>(`/dashboard${qs(p)}`),
  ratings: (p: BranchQ & { period?: string } = {}) => http.get<Ratings>(`/payroll/ratings${qs(p)}`, { silent: true }),
  pnl: (p: BranchQ & { period: string; date_from?: string | null; date_to?: string | null }) => http.get<Pnl>(`/finance/pnl${qs(p)}`),
  categories: () => http.get<ExpenseCategory[]>('/expense-categories'),
  createCategory: (body: { name: string; code?: string }) => http.post<ExpenseCategory>('/expense-categories', body, { silent: true }),
  renameCategory: (id: number, name: string) => http.patch<ExpenseCategory>(`/expense-categories/${id}`, { name }),
  archiveCategory: (id: number) => http.post<void>(`/expense-categories/${id}/archive`),
  expenses: (p: BranchQ & { period?: string; date_from?: string | null; date_to?: string | null; category_id?: number | null; limit?: number; offset?: number }) =>
    http.get<Page<Expense>>(`/expenses${qs(p)}`),
  createExpense: (body: ExpenseIn) => http.post<Expense>('/expenses', body, { silent: true }),
  updateExpense: (id: number, body: ExpenseIn) => http.patch<Expense>(`/expenses/${id}`, body, { silent: true }),
  archiveExpense: (id: number) => http.post<null>(`/expenses/${id}/archive`),
  exportPayments: (p: BranchQ & { period: string }) => download(`/finance/export/payments.xlsx${qs(p)}`, `payments-${p.period}.xlsx`),
  exportPnl: (p: BranchQ & { period: string }) => download(`/finance/export/pnl.xlsx${qs(p)}`, `pnl-${p.period}.xlsx`),
}

export interface NormCell { n: number; over: number; bonus: number; names: string[] }
export interface NormTable {
  month: string
  norm: number
  from: string
  sections: { kind: 'trial_visit' | 'sale'; people: { id: number; name: string }[]; days: { day: string; cells: (NormCell | null)[] }[]; totals: { n: number; over: number; bonus: number }[] }[]
}
