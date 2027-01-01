import { http, qs } from './http'

export interface ScheduleRuleRef {
  id: number
  weekdays: number[]
  start: string
  end: string
  room_id: number
  /** YYYY-MM-DD */
  valid_from?: string
  valid_to?: string | null
}

export interface Group {
  id: number
  name: string
  branch_id: number
  /** empty for an open lesson (kind «club») */
  level_id: number | null
  teacher_id: number
  room_id: number | null
  capacity: number
  starts_on: string | null
  status: 'recruiting' | 'active' | 'finished'
  /** group | duo (2 students) | individual (1 student) */
  kind?: CourseKind
  chat_id: number | null
  members: number
  teacher_name: string | null
  schedule: ScheduleRuleRef[]
  /** ended or replaced schedules, kept for the record */
  old_schedule?: ScheduleRuleRef[]
}

export type CourseKind = 'group' | 'duo' | 'individual' | 'club'
export const COURSE_KINDS: CourseKind[] = ['group', 'duo', 'individual', 'club']
/** Sprite icon per format: one person, two people, a group */
export type LessonKind = CourseKind | 'support'
export const KIND_ICON: Record<LessonKind, string> = { individual: 'user', duo: 'users', group: 'groups', club: 'speaking', support: 'idea' }

export interface GroupIn {
  name: string
  branch_id: number
  level_id: number | null
  teacher_id: number
  room_id: number | null
  capacity: number
  starts_on: string | null
  status: Group['status']
  kind?: CourseKind
}

export interface GroupMember {
  student_id: number
  full_name: string
  joined_on: string
  lessons_left: number | null
  status: string
}

export interface RuleIn {
  weekdays: number[]
  start_time: string
  end_time: string
  room_id: number
  valid_from: string
  valid_to?: string | null
}

export interface Lesson {
  id: number
  branch_id: number
  group_id: number | null
  student_id: number | null
  level_id: number | null
  teacher_id: number
  actual_teacher_id: number | null
  room_id: number
  starts_at: string
  ends_at: string
  status: 'planned' | 'done' | 'cancelled'
  cancel_reason: string | null
  closure_id?: number | null
  attendance_marked_at: string | null
  topic: string | null
  /** Speaking Club: the methodist's topic, and the speaker's report after the lesson */
  plan_topic?: string | null
  on_plan?: boolean | null
  off_plan_note?: string | null
  group_name: string | null
  kind?: LessonKind
  teacher_name: string | null
  room_name: string | null
  trials: number
  /** support lesson: names of the students it is for */
  students?: string[]
  moved_from_id?: number | null
  moved_from_at?: string | null
  moved_to_id?: number | null
  moved_to_at?: string | null
  frozen?: boolean
  plan_item_id?: number | null
  plan_no?: number | null
  plan_title?: string | null
  plan_kind?: string | null
  plan_guess?: boolean
  test_session_id?: number | null
  test_title?: string | null
  /** «Final Test» / «Progress Test»: the group writes it at this lesson, no trial visitors */
  trial_block?: string | null
  test_status?: string | null
}

export type AttendanceStatus = 'present' | 'late' | 'absent' | 'excused'

export interface RosterRow {
  student_id: number | null
  lead_id: number | null
  full_name: string
  is_trial: boolean
  status: AttendanceStatus | null
  grade: number | null
  comment: string | null
  stars: number
  lessons_left: number | null
  frozen: boolean
  blocked: boolean
  trial_level_id?: number | null
  trial_note?: string | null
}

export interface Roster {
  lesson: Lesson
  can_edit: boolean
  needs_reason: boolean
  rows: RosterRow[]
  plan?: { id: number; no: number; month: number; num: number; title: string; kind: string }[]
  /** only an ordinary group must pick the plan lesson; duo and individual may leave it empty */
  plan_required?: boolean
  can_plan_topic?: boolean
  /** teacher's pay of the lesson and its corrections: only administrators get it */
  pay?: LessonPay | null
}

export interface LessonPay {
  amount: number
  teacher: string | null
  description: string
  fixed: boolean
  locked: boolean
  history: { at: string; by: string | null; kind: 'pay' | 'marks'; reason: string | null; before: number | null; after: number | null }[]
}

export interface MarkIn {
  student_id: number | null
  lead_id: number | null
  status: AttendanceStatus
  grade: number | null
  comment: string | null
  stars: number
}

export interface Homework {
  id: number
  group_id: number
  lesson_id: number | null
  title: string
  body: string | null
  due_at: string | null
  created_at: string
  submitted: number
  checked: number
  vocab?: import('./vocab').VocabTopic[]
}

export interface HomeworkIn {
  title: string
  body: string | null
  due_at: string | null
  lesson_id: number | null
}

export type SubmissionStatus = 'assigned' | 'submitted' | 'checked'

export interface HomeworkSubmission {
  student_id: number
  full_name: string
  status: SubmissionStatus
  answer: string | null
  file_url: string | null
  grade: number | null
  teacher_comment: string | null
  submitted_at: string | null
}

export interface LessonQuery {
  from: string
  to: string
  branch_id?: number | null
  room_id?: number | null
  teacher_id?: number | null
  group_id?: number | null
  include_cancelled?: boolean
}

/** GET /groups/{id}/methodics: held lessons, newest first, with the plan lesson picked and the teacher's description */
export interface Methodics {
  total: number
  done: number
  off_plan: number
  items: { lesson_id: number; at: string; teacher: string; plan_no: number | null; plan_title: string | null; plan_kind: string | null; note: string | null; off_plan: boolean; expected: string | null }[]
}

export interface GroupLevelRow { level_id: number; level: string | null; started_on: string | null; finished_on: string | null; students: number; certificates: number }
export interface StudentLevelRow { level_id: number; level: string; group_id: number; group: string; finished_on: string; certificate_id: number | null }

export const academicsApi = {
  groups: (p: { branch_id?: number | null; level_id?: number | null; teacher_id?: number | null } = {}) =>
    http.get<Group[]>(`/groups${qs(p)}`),
  group: (id: number) => http.get<Group>(`/groups/${id}`),
  createGroup: (body: GroupIn) => http.post<Group>('/groups', body),
  updateGroup: (id: number, body: GroupIn) => http.patch<Group>(`/groups/${id}`, body),
  restoreGroup: (id: number, preview = false) =>
    http.post<{ members: string[]; members_skipped: string[]; lessons: number; lessons_skipped: string[]; rules: number }>(`/groups/${id}/restore${preview ? '?preview=true' : ''}`),
  archiveGroup: (id: number, finished_on?: string) => http.post<null>(`/groups/${id}/archive`, { finished_on }),
  members: (id: number) => http.get<GroupMember[]>(`/groups/${id}/members`),
  groupLevels: (id: number) => http.get<{ items: GroupLevelRow[]; next_level_id: number | null; can_change: boolean }>(`/groups/${id}/levels`),
  levelUp: (id: number, body: { level_id: number; on: string; remove: number[] }) => http.post<{ removed: number }>(`/groups/${id}/level-up`, body, { silent: true }),
  studentLevels: (id: number) => http.get<StudentLevelRow[]>(`/students/${id}/levels`),
  methodics: (id: number) => http.get<Methodics>(`/groups/${id}/methodics`, { silent: true }),
  addMember: (id: number, student_id: number, joined_on?: string) => http.post<{ ok: boolean }>(`/groups/${id}/members`, { student_id, joined_on }),
  memberSince: (id: number, studentId: number, joined_on: string) => http.patch<{ ok: boolean }>(`/groups/${id}/members/${studentId}`, { joined_on }),
  removeMember: (id: number, studentId: number) => http.delete(`/groups/${id}/members/${studentId}`),
  addRule: (id: number, body: RuleIn) =>
    http.post<{ rule_id: number; created: number; past?: number; conflicts: string[] }>(`/groups/${id}/schedule`, body, { silent: true }),
  changeRule: (ruleId: number, body: { weekdays: number[]; start_time: string; end_time: string; room_id: number; valid_from: string }) =>
    http.post<{ rule_id: number; created: number; past?: number; replaced: number }>(`/schedule-rules/${ruleId}/change`, body, { silent: true }),
  endRule: (ruleId: number) => http.delete(`/schedule-rules/${ruleId}`),
  lessons: (q: LessonQuery) => http.get<Lesson[]>(`/lessons${qs({ ...q })}`),
  createLesson: (body: { group_id?: number | null; student_id?: number | null; teacher_id: number; room_id: number; starts_at: string; ends_at: string; topic?: string | null; support?: boolean; student_ids?: number[] }) =>
    http.post<Lesson>('/lessons', body, { silent: true }),
  cancel: (id: number, reason: string) => http.post<Lesson>(`/lessons/${id}/cancel`, { reason }),
  backfill: (body: { date_from: string; date_to: string; branch_id?: number | null; members_from_start: boolean }) =>
    http.post<{ created: number; groups: number; members: number; conflicts: string[] }>('/schedule/backfill', body, { silent: true }),
  deleteLesson: (id: number) => http.delete<void>(`/lessons/${id}`, { silent: true }),
  lessonRights: () => http.get<{ reschedule: boolean }>('/lesson-rights', { silent: true }),
  moveOptions: (id: number, starts_at: string, ends_at: string) =>
    http.get<{ busy_room_ids: number[]; teacher_busy: boolean }>(`/lessons/${id}/move-options?starts_at=${encodeURIComponent(starts_at)}&ends_at=${encodeURIComponent(ends_at)}`, { silent: true }),
  move: (id: number, body: { starts_at: string; ends_at: string; room_id?: number | null; reason?: string | null }) =>
    http.post<Lesson>(`/lessons/${id}/move`, body, { silent: true }),
  substitute: (id: number, teacher_id: number) => http.post<Lesson>(`/lessons/${id}/substitute`, { teacher_id }, { silent: true }),
  fixPay: (lessonId: number, body: { amount: number | null; reason: string }) => http.put<LessonPay>(`/lessons/${lessonId}/pay`, body),
  roster: (lessonId: number) => http.get<Roster>(`/lessons/${lessonId}/attendance`),
  planTopic: (lessonId: number, topic: string | null) => http.put<Lesson>(`/lessons/${lessonId}/plan-topic`, { topic }),
  mark: (lessonId: number, body: { marks: MarkIn[]; reason?: string | null; topic?: string | null; plan_item_id?: number | null; on_plan?: boolean | null; off_plan_note?: string | null }) =>
    http.put<Roster>(`/lessons/${lessonId}/attendance`, body),
  homework: (groupId: number) => http.get<Homework[]>(`/groups/${groupId}/homework`, { silent: true }),
  addHomework: (groupId: number, body: Partial<HomeworkIn> & { title: string }) =>
    http.post<Homework>(`/groups/${groupId}/homework`, body, { silent: true }),
  editHomework: (id: number, body: Partial<HomeworkIn>) => http.patch<Homework>(`/homework/${id}`, body, { silent: true }),
  archiveHomework: (id: number) => http.post<void>(`/homework/${id}/archive`),
  /** One row per active group member */
  submissions: (id: number) => http.get<HomeworkSubmission[]>(`/homework/${id}/submissions`),
  check: (id: number, studentId: number, body: { grade: number | null; comment: string | null }) =>
    http.put<void>(`/homework/${id}/submissions/${studentId}`, body, { silent: true }),
}

/** «Школа не работает» (owner's ТЗ 01.01.2027): days off, holidays, vacations; mass cancelling. */
export type ClosureKind = 'weekend' | 'holiday' | 'vacation'
export interface Closure { id: number; kind: ClosureKind; kind_name: string; reason: string; label: string; date_from: string; date_to: string; branch_id: number | null; branch: string | null; lessons: number; by: string | null; at: string }
export interface ClosurePreview { rows: { day: string; branch_id: number; branch: string; lessons: number }[]; total: number }
export interface ClosureRange { date_from: string; date_to: string; branch_id: number | null }
export const closuresApi = {
  list: (f: { date_from: string; date_to: string; branch_id?: number | null }) =>
    http.get<{ items: Closure[]; can_edit: boolean; whole_school: boolean }>(`/closures${qs(f)}`, { silent: true }),
  preview: (b: ClosureRange) => http.post<ClosurePreview>('/closures/preview', b),
  create: (b: ClosureRange & { kind: ClosureKind; reason: string }) => http.post<Closure>('/closures', b),
  remove: (id: number) => http.delete<{ lessons_back: number; lessons_busy: number }>(`/closures/${id}`),
  bulkPreview: (b: ClosureRange & { teacher_id?: number | null; group_id?: number | null }) => http.post<ClosurePreview>('/lessons/bulk-cancel?preview=true', b),
  bulk: (b: ClosureRange & { teacher_id?: number | null; group_id?: number | null; reason: string }) => http.post<{ cancelled: number }>('/lessons/bulk-cancel', b),
}
