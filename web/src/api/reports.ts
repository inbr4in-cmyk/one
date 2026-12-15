import { download, http, qs } from './http'

export interface ReportFilter { date_from: string; date_to: string; branch_id?: number | null; manager_id?: number | null; teacher_id?: number | null }
export interface ManagerRow {
  user_id: number; name: string; new: number; worked: number; actions: number; trial_booked: number; trial_done: number; paid: number
  lost: number; conversion: number | null; tasks_done: number; tasks_overdue: number; sales: number; sales_sum: number; bonus: number; returned: number
}
export interface TeacherRow {
  user_id: number; name: string; planned: number; held: number; held_pct: number | null; not_marked: number; cancelled: number; subs: number
  plan_pct: number | null; attendance_pct: number | null; pay_lessons: number; pay_other: number; pay_total: number
}
export interface Report<R> { period: [string, string]; rows: R[]; total: Partial<R>; people: { id: number; name: string }[] }

export interface StudentState { status?: string; status_since?: string | null; status_until?: string | null; task_on?: string | null }
export interface LeaveRow extends StudentState { student_id: number; name: string; state: 'left' | 'open' | 'stays'; left_on: string | null; reason: string | null; responsible: string; task_id: number | null }
export interface AbsenceRow extends StudentState { student_id: number; name: string; misses: number; reason: string | null; open: boolean; responsible: string; task_id: number }
export interface TasksReport { period: [string, string]; leave: { count: number; rows: LeaveRow[] }; absence: { count: number; rows: AbsenceRow[] } }

/** «Отчёты»: administrators only (the server checks) */
export const reportsApi = {
  managers: (f: ReportFilter) => http.get<Report<ManagerRow>>(`/reports/managers${qs({ ...f })}`),
  teachers: (f: ReportFilter) => http.get<Report<TeacherRow>>(`/reports/teachers${qs({ ...f })}`),
  tasks: (f: ReportFilter) => http.get<TasksReport>(`/reports/tasks${qs({ date_from: f.date_from, date_to: f.date_to, branch_id: f.branch_id })}`),
  tasksXlsx: (f: ReportFilter, kind: 'leave' | 'absence') => download(`/reports/tasks.xlsx${qs({ date_from: f.date_from, date_to: f.date_to, branch_id: f.branch_id, kind })}`, `${kind}.xlsx`),
  managersXlsx: (f: ReportFilter) => download(`/reports/managers.xlsx${qs({ ...f })}`, 'managers.xlsx'),
  teachersXlsx: (f: ReportFilter) => download(`/reports/teachers.xlsx${qs({ ...f })}`, 'teachers.xlsx'),
}
