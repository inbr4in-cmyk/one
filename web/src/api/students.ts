import { download, http, qs } from './http'
import type { Page } from './org'

export type StudentStatus = 'lead' | 'trial' | 'active' | 'waiting' | 'frozen' | 'finished' | 'left'
export const STUDENT_STATUSES: StudentStatus[] = ['active', 'waiting', 'trial', 'lead', 'frozen', 'finished', 'left']

export interface StudentListItem {
  id: number
  full_name: string
  phone: string | null
  branch_id: number
  level_id: number | null
  status: StudentStatus
  group_names: string[]
  lessons_left: number
  money_balance: number
  last_payment_at: string | null
  last_visit_at: string | null
  age: number | null
  birth_date?: string | null
  /** Months with the school; null when no real start date is known */
  months?: number | null
  /** the teacher's view: payments, the balance and the contract are closed */
  limited?: boolean
}

export interface Guardian {
  id: number
  user_id: number
  full_name: string
  phone: string | null
  relation: string | null
  notify: boolean
}

export interface StudentGroupRef {
  id: number
  name: string
  joined_on: string
  left_on: string | null
  level_id: number
  teacher_id: number
}

export interface Student extends StudentListItem {
  birth_date: string | null
  photo_url: string | null
  source: string | null
  notes: string | null
  contract_no?: string | null
  contract_date?: string | null
  name_en?: string | null
  gender?: 'm' | 'f' | null
  study_start?: string | null
  no_greet?: boolean
  gift_until?: string | null
  sales_user_id: number | null
  office_user_id: number | null
  user_id: number | null
  /** the login of a student without his own phone */
  portal_login?: string | null
  stars: number
  coins: number
  /** current subscription (абонемент), if any */
  subscription?: { name: string; valid_to: string } | null
  /** «Ушёл» waits for the methodist's decision */
  leave_request?: { at: string; by: string | null; left_on?: string | null } | null
  can_decide_leave?: boolean
  leave_reason?: string | null
  return_note?: string | null
  /** money of the latest course payment that can still pay for a book */
  book_from_payment?: number
  balance: { lessons_paid: number; lessons_done: number; lessons_left: number; money_balance: number; lesson_price: number }
  guardians: Guardian[]
  groups: StudentGroupRef[]
  created_at: string
  archived_at: string | null
}

export interface LedgerEntry {
  id: number
  at: string
  kind: string
  lessons_delta: number
  money_delta: number
  lesson_price: number
  lessons_after: number
  money_after: number
  note: string | null
}

export interface GuardianIn {
  full_name: string
  phone: string
  relation?: string | null
  notify?: boolean
  locale?: 'ru' | 'kk'
}

export interface StudentIn {
  full_name: string
  birth_date?: string | null
  phone?: string | null
  branch_id: number
  level_id?: number | null
  source?: string | null
  notes?: string | null
  guardians: GuardianIn[]
  create_account: boolean
  contract_no?: string | null
  contract_date?: string | null
}

export interface TransferPreview {
  from_group: string | null
  to_group: string
  from_level: string | null
  to_level: string
  same_price: boolean
  lessons_before: number
  money_before: number
  old_price: number
  new_price: number
  value: number
  lessons_after: number
  money_after: number
  book_hint: string | null
}

export interface Attempt {
  id: number
  test_id: number
  auto_score: number
  manual_score: number | null
  score: number
  status: string
  recommended_level_id: number | null
  test_title: string | null
  test_kind: string | null
  max_score: number | null
  finished_at: string | null
  duration_sec?: number | null
  session_id?: number | null
  /** a score typed in by hand from before the site */
  old_id?: number | null
  can_delete?: boolean
}

/** GET /students/{id}/attendance: newest first. */
export interface AttendanceMark {
  lesson_id: number
  at: string
  group: string | null
  status: 'present' | 'absent' | 'late' | 'excused'
  charged: boolean
  grade: number | null
  comment: string | null
  support?: boolean
  topic?: string | null
  /** why the student missed: written when the absence task was closed */
  reason?: string | null
}

export interface StudentFilters {
  q?: string
  branch_id?: number | null
  status?: string
  level_id?: number | null
  group_id?: number | null
  debt?: boolean
  /** birthdays today / in the coming 7 days / this month */
  birthday?: 'today' | 'week' | 'month'
  archived?: boolean
  limit?: number
  offset?: number
}

export const studentsApi = {
  /** Excel of the filtered list: administrators only (the server checks) */
  exportList: (f: Omit<StudentFilters, 'limit' | 'offset'>) => download(`/students/export.xlsx${qs({ ...f })}`, `students.xlsx`),
  list: (f: StudentFilters) => http.get<Page<StudentListItem>>(`/students${qs({ ...f })}`),
  get: (id: number) => http.get<Student>(`/students/${id}`),
  create: (body: StudentIn) => http.post<Student>('/students', body),
  update: (id: number, body: Partial<StudentIn> & { status?: 'active' | 'waiting' | 'finished' | 'left'; name_en?: string | null; gender?: 'm' | 'f'; study_start?: string; no_greet?: boolean; leave_reason?: string | null; return_note?: string | null; left_on?: string | null; return_on?: string | null }) => http.patch<Student>(`/students/${id}`, body),
  leaveDecision: (id: number, body: { left: boolean; reason: string; return_note?: string | null; left_on?: string | null; return_on?: string | null }) =>
    http.post<Student>(`/students/${id}/leave-decision`, body, { silent: true }),
  addGuardian: (id: number, g: GuardianIn) => http.post<Student>(`/students/${id}/guardians`, g),
  editGuardian: (id: number, gid: number, g: { full_name?: string; phone?: string; relation?: string | null; notify?: boolean }) =>
    http.patch<Student>(`/students/${id}/guardians/${gid}`, g, { silent: true }),
  removeGuardian: (id: number, gid: number) => http.delete<Student>(`/students/${id}/guardians/${gid}`),
  history: (id: number) => http.get<HistoryItem[]>(`/students/${id}/history`),
  ledger: (id: number) => http.get<LedgerEntry[]>(`/students/${id}/ledger`),
  transferPreview: (id: number, to_group_id: number) =>
    http.post<TransferPreview>(`/students/${id}/transfer/preview`, { to_group_id }),
  transfer: (id: number, to_group_id: number, reason: string | null, on?: string | null) =>
    http.post<Student>(`/students/${id}/transfer`, { to_group_id, reason, on: on || null }),
  moveBranch: (id: number, branch_id: number, reason: string) => http.post<Student>(`/students/${id}/branch`, { branch_id, reason }),
  freeze: (id: number, starts_on: string, ends_on: string, reason: string | null) =>
    http.post<Student>(`/students/${id}/freeze`, { starts_on, ends_on, reason }),
  unfreeze: (id: number) => http.post<Student>(`/students/${id}/unfreeze`),
  archive: (id: number) => http.post<null>(`/students/${id}/archive`),
  account: (id: number) => http.post<Student>(`/students/${id}/account`),
  passwordReset: (id: number) => http.post<null>(`/students/${id}/password-reset`),
  /** login + password for a student without his own phone; the password comes back once */
  /** «Это номер родителя»: the child's phone moves to «Родители» */
  phoneToParent: (id: number) => http.post<Student>(`/students/${id}/phone-to-parent`, {}),
  loginAccess: (id: number, login: string | null) => http.post<{ login: string; password: string }>(`/students/${id}/login`, { login }),
  restore: (id: number) => http.post<null>(`/students/${id}/restore`, {}, { silent: true }),
  tests: (id: number) => http.get<Attempt[]>(`/students/${id}/tests`, { silent: true }),
  addOldTest: (id: number, body: { level_id: number; kind: 'progress' | 'final'; number: number; score: number; max_score: number; taken_on: string | null }) =>
    http.post<{ id: number }>(`/students/${id}/old-tests`, body, { silent: true }),
  mayAddOldTest: (id: number) => http.get<{ allowed: boolean }>(`/students/${id}/old-tests/allowed`, { silent: true }),
  removeOldTest: (id: number, scoreId: number) => http.delete(`/students/${id}/old-tests/${scoreId}`),
  attendanceMonth: (id: number, month: string) =>
    http.get<{ month: string; marks: (AttendanceMark & { date: string; time: string })[]; frozen: string[] }>(`/students/${id}/attendance-month?month=${month}`, { silent: true }),
  attendance: (id: number) => http.get<AttendanceMark[]>(`/students/${id}/attendance`, { silent: true }),
}

export interface HistoryItem { at: string; kind: 'created' | 'group' | 'transfer' | 'status' | 'level' | 'branch' | 'freeze' | 'other'; text: string; actor: string | null }
