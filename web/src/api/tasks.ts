import { http, qs } from './http'
import type { Page } from './org'

export type TaskStatus = 'new' | 'in_progress' | 'review' | 'done' | 'cancelled'
export type TaskPriority = 'low' | 'normal' | 'high'
export type TaskLink = 'student' | 'lead' | 'group' | 'lesson' | 'candidate' | 'birthday' | 'creative' | 'closure_ask'

export interface Task {
  id: number
  title: string
  description: string | null
  creator_id: number
  creator_name: string | null
  branch_id: number | null
  priority: TaskPriority
  due_at: string | null
  status: TaskStatus
  done_at: string | null
  overdue: boolean
  link_type: TaskLink | null
  link_id: number | null
  link_title?: string | null
  recurrence: 'daily' | 'weekly' | null
  assignees: { id: number; full_name: string }[]
  comments: number
  created_at: string
  kind?: TaskKind
  support?: SupportInfo | null
  trial?: TrialInfo | null
  debt?: DebtInfo | null
  freeze?: FreezeAsk | null
  kaspi?: KaspiPay | null
  lesson_change?: LessonChange | null
}

/** A support-lesson request: the teacher asks, the branch admin sets the lesson, the teacher reports */
export interface SupportLesson { id: number; starts_at: string; ends_at: string; minutes: number; teacher_id: number | null; teacher: string | null; room: string | null; topic: string | null; marked: boolean; cancelled: boolean; reported?: boolean }
export interface SupportInfo {
  stage: 'request' | 'scheduled' | 'done' | 'declined'
  students: { id: number; full_name: string }[]
  lesson: SupportLesson | null
  /** every lesson the admin set for the request (owner, 11.12.2026) */
  lessons?: SupportLesson[]
}

/** After a trial lesson: the teacher writes the level, then the branch admin decides on the group */
export interface TrialInfo {
  stage: 'teacher' | 'admin'
  lead_id: number | null
  lead: string | null
  lesson_at: string | null
  teacher_id: number | null
  teacher: string | null
  level_id: number | null
  level: string | null
  text: string | null
}

/** What a task is about: the list is filtered by it */
export type TaskKind = 'leave' | 'absence' | 'support' | 'trial' | 'debt' | 'freeze' | 'kaspi' | 'feedback' | 'lesson' | 'other'
/** A freeze asked from the cabinet: the admin of the branch agrees or declines */
export interface FreezeAsk { id: number; status: 'pending' | 'approved' | 'declined'; starts_on: string; ends_on: string; reason: string | null; answer: string | null; asked_at: string; decided_at: string | null; student_id?: number | null; student?: string | null; max_days?: number }
/** A Kaspi payment opened from the app (owner, 15.12.2026): who opened Kaspi, for whom, how much, and what they answered after */
/** A teacher asks to cancel or move a lesson; the branch admin approves (owner, 22.12.2026) */
export interface LessonChange {
  action: 'cancel' | 'move'
  reason: string
  starts_at: string | null
  ends_at: string | null
  room_id: number | null
  room: string | null
  asked_by: string | null
  lesson_id: number
  lesson_starts_at: string | null
  lesson_status: string | null
  decision: 'approved' | 'declined' | null
  admin_text: string | null
  new_lesson_id: number | null
}
export interface KaspiPay {
  id: number; student_id: number | null; amount: number | null; state: 'opened' | 'paid' | 'not_paid'; opened_at: string; answered_at: string | null
  decision?: 'accepted' | 'not_found' | null; admin_text?: string | null; student?: string | null; payer?: string | null; payer_phone?: string | null; payer_kind?: string | null; payment_id?: number | null
}
export type DebtResult = 'promised' | 'no_answer' | 'refused'
export interface DebtInfo { student_id: number | null; student: string | null; lessons: number; since: string | null; last_payment_at: string | null; result: DebtResult | null; promise_date: string | null; tries: number }
export interface DebtorRow {
  student_id: number; name: string; phone: string | null; branch_id: number; branch: string | null; lessons: number; since: string | null; days: number | null
  last_payment_at: string | null; task_id: number | null; result: DebtResult | null; promise_date: string | null; tries: number
}
export interface Debtors { items: DebtorRow[]; count: number; lessons: number; branches: { branch_id: number; branch: string | null; count: number; lessons: number }[] }

export interface TaskIn {
  title: string
  description?: string | null
  branch_id?: number | null
  priority: TaskPriority
  due_at?: string | null
  assignee_ids: number[]
  link_type?: TaskLink | null
  link_id?: number | null
  recurrence?: 'daily' | 'weekly' | null
}

export interface TaskComment {
  id: number
  author_id: number
  author: string
  at: string
  text: string
  file_url: string | null
}

export const tasksApi = {
  list: (p: { box: 'mine' | 'created' | 'all'; status?: TaskStatus | ''; overdue?: boolean; branch_id?: number | null; sort?: 'new' | 'due'; kind?: TaskKind | ''; user_id?: number | null; role?: string; limit?: number; offset?: number }) =>
    http.get<Page<Task>>(`/tasks${qs(p)}`),
  get: (id: number) => http.get<Task>(`/tasks/${id}`, { silent: true }),
  create: (body: TaskIn) => http.post<Task>('/tasks', body, { silent: true }),
  patch: (id: number, body: Partial<Omit<TaskIn, 'branch_id' | 'link_type' | 'link_id' | 'recurrence'>> & { status?: TaskStatus; result?: string }) =>
    http.patch<Task>(`/tasks/${id}`, body),
  comments: (id: number) => http.get<TaskComment[]>(`/tasks/${id}/comments`),
  comment: (id: number, text: string) => http.post<{ id: number; at: string }>(`/tasks/${id}/comments`, { text }),
  archive: (id: number) => http.post<null>(`/tasks/${id}/archive`),
}

export const supportApi = {
  ask: (body: { student_ids: number[]; reason: string }) => http.post<Task>('/tasks/support', body, { silent: true }),
  schedule: (id: number, body: { teacher_id: number; room_id: number; starts_at: string; ends_at: string }) => http.post<Task>(`/tasks/${id}/support/schedule`, body, { silent: true }),
  decline: (id: number, reason: string) => http.post<Task>(`/tasks/${id}/support/decline`, { reason }, { silent: true }),
  report: (id: number, body: { topic: string; text: string; lesson_id?: number }) => http.post<Task>(`/tasks/${id}/support/report`, body, { silent: true }),
}

export const freezeAskApi = {
  decide: (id: number, body: { approve: boolean; starts_on?: string | null; ends_on?: string | null; text: string | null }) => http.post<Task>(`/tasks/${id}/freeze-result`, body, { silent: true }),
  mine: (studentId: number) => http.get<{ request: FreezeAsk | null; max_days: number; can_ask: boolean }>(`/portal/students/${studentId}/freeze-request`, { silent: true }),
  ask: (studentId: number, body: { starts_on: string; ends_on: string; reason: string }) => http.post<{ request: FreezeAsk }>(`/portal/students/${studentId}/freeze-request`, body, { silent: true }),
}
export const kaspiPayApi = {
  result: (id: number, body: { accepted: boolean; payment_id?: number | null; text?: string | null }) => http.post<Task>(`/tasks/${id}/kaspi-result`, body, { silent: true }),
  start: (studentId: number, amount: number) => http.post<{ pay_url: string; request: KaspiPay }>(`/portal/students/${studentId}/kaspi-pay`, { amount }, { silent: true }),
  pending: (studentId: number) => http.get<{ pending: KaspiPay | null }>(`/portal/students/${studentId}/kaspi-pay`, { silent: true }),
  answer: (id: number, paid: boolean) => http.post<{ request: KaspiPay }>(`/portal/kaspi-pay/${id}/answer`, { paid }, { silent: true }),
}
export const debtApi = {
  result: (id: number, body: { result: DebtResult; promise_date: string | null; text: string | null }) => http.post<Task>(`/tasks/${id}/debt-result`, body, { silent: true }),
  list: (branch_id: number | null) => http.get<Debtors>(`/debtors${branch_id ? `?branch_id=${branch_id}` : ''}`),
}
export const trialLevelApi = {
  send: (id: number, body: { level_id: number | null; text: string }) => http.post<Task>(`/tasks/${id}/trial-level`, body, { silent: true }),
}

export const lessonChangeApi = {
  current: (lessonId: number) => http.get<{ request: Task | null; can_ask?: boolean }>(`/lessons/${lessonId}/change-request`, { silent: true }),
  ask: (lessonId: number, body: { action: 'cancel' | 'move'; reason: string; starts_at?: string; ends_at?: string; room_id?: number | null }) =>
    http.post<{ request: Task }>(`/lessons/${lessonId}/change-request`, body, { silent: true }),
  result: (taskId: number, body: { approve: boolean; text?: string | null; starts_at?: string | null; ends_at?: string | null; room_id?: number | null }) =>
    http.post<Task>(`/tasks/${taskId}/lesson-change-result`, body, { silent: true }),
}
