import { blob, http, qs } from './http'

/** Test builder (backend/app/modules/assessment/router.py) and the public QR placement test. */
export type TestKind = 'placement' | 'progress' | 'final' | 'training'
export type QuestionKind = 'single' | 'multi' | 'text' | 'input' | 'video'

export interface ScaleRow {
  min: number
  level_id: number | null
}

export interface Test {
  id: number
  kind: TestKind
  title: string
  level_id: number | null
  max_score: number
  pass_score: number | null
  time_limit_min: number | null
  scale: ScaleRow[] | Record<string, unknown>
  is_published: boolean
  questions: number
  /** made of timed stages: staff can try it themselves */
  staged?: boolean
}

export type TestIn = Omit<Test, 'id' | 'questions' | 'scale' | 'staged'> & { scale: ScaleRow[] }

export interface Question {
  id: number
  order: number
  kind: QuestionKind
  text: string
  options: string[]
  correct: number[]
  points: number
  /** a staged test: the stage (task) and the accepted typed answers */
  part?: string | null
  accept?: string[] | null
}

export type QuestionIn = Omit<Question, 'id'>
export interface TestPart { id: string; section?: string | null; title?: string | null; minutes: number; hint?: string | null; text_title?: string | null; text?: string | null; seconds?: number | null; words?: unknown; audio?: unknown }

export const testsApi = {
  list: (kind?: TestKind) => http.get<Test[]>(`/tests${kind ? `?kind=${kind}` : ''}`),
  create: (body: TestIn) => http.post<Test>('/tests', body),
  update: (id: number, body: TestIn) => http.put<Test>(`/tests/${id}`, body),
  questions: (id: number) => http.get<Question[]>(`/tests/${id}/questions`),
  addQuestion: (testId: number, body: QuestionIn) => http.post<Question>(`/tests/${testId}/questions`, body, { silent: true }),
  updateQuestion: (id: number, body: QuestionIn) => http.put<Question>(`/questions/${id}`, body, { silent: true }),
  archiveQuestion: (id: number) => http.post<void>(`/questions/${id}/archive`),
  parts: (id: number) => http.get<TestPart[]>(`/tests/${id}/parts`),
  remove: (id: number) => http.post<void>(`/tests/${id}/archive`),
  setParts: (id: number, parts: TestPart[]) => http.put<TestPart[]>(`/tests/${id}/parts`, parts.map((p) => ({ id: p.id, section: p.section ?? null, title: p.title ?? null, minutes: p.minutes, hint: p.hint ?? null, text_title: p.text_title ?? null, text: p.text ?? null, seconds: p.seconds ?? null })), { silent: true }),
  branchQr: (branchId: number) => http.get<{ token: string; path: string }>(`/branches/${branchId}/qr`),
}

/* ---------- public, no login ---------- */
export interface PublicQuestion {
  id: number
  kind: QuestionKind
  text: string
  options: string[]
}

export interface PublicTest {
  branch: string
  title: string
  time_limit_min: number | null
  questions: PublicQuestion[]
}

export interface StartIn {
  name: string
  phone: string
  age: number | null
  parent_name: string | null
  parent_phone: string | null
  consent: boolean
}

/**
 * Answers as the router's `score()` reads them: `{ "<question id>": [option indexes] | "free text" }`.
 * Single choice sends a one-element list.
 */
export type Answers = Record<string, number[] | string>

export interface PlacementResult {
  score: number
  max: number
  level: string | null
}

const pub = { auth: false, silent: true } as const

export const placementApi = {
  get: (token: string) => http.get<PublicTest>(`/public/placement/${encodeURIComponent(token)}`, pub),
  start: (token: string, body: StartIn) =>
    http.post<{ attempt_id: number; attempt_token: string }>(`/public/placement/${encodeURIComponent(token)}/start`, body, pub),
  submit: (attemptToken: string, answers: Answers) =>
    http.post<PlacementResult>('/public/placement/submit', { attempt_token: attemptToken, answers }, pub),
}

/** «Оценка урока» by QR: staff make a link for a group's lesson, students answer without logging in. */
export interface SurveyQuestion {
  text: string
  kind: 'stars' | 'text'
}
export interface SurveyLink {
  token: string
  path: string
  lesson_id: number
  lesson: string
  group: string
  answers: number
}
export interface PublicSurvey {
  group: string | null
  teacher: string | null
  lesson: string
  open: boolean
  questions: SurveyQuestion[]
}
export interface SurveyResults {
  lessons: {
    survey_id: number
    lesson_id: number
    at: string
    group: string | null
    teacher: string | null
    answers: number
    avg: number | null
    questions: { text: string; kind: 'stars' | 'text'; avg?: number | null; count?: number; comments?: string[] }[]
  }[]
  teachers: { teacher_id: number; teacher: string | null; lessons: number; answers: number; avg: number | null }[]
}
export const surveyApi = {
  questions: () => http.get<SurveyQuestion[]>('/lesson-surveys/questions'),
  setQuestions: (questions: SurveyQuestion[]) => http.put<SurveyQuestion[]>('/lesson-surveys/questions', { questions }, { silent: true }),
  open: (group_id: number) => http.post<SurveyLink>('/lesson-surveys', { group_id }, { silent: true }),
  results: (p: { branch_id?: number | null } = {}) => http.get<SurveyResults>(`/lesson-surveys/results${qs(p)}`),
  get: (token: string) => http.get<PublicSurvey>(`/public/lesson-survey/${encodeURIComponent(token)}`, pub),
  answer: (token: string, answers: (number | string | null)[]) =>
    http.post<{ ok: boolean }>(`/public/lesson-survey/${encodeURIComponent(token)}`, { answers }, pub),
}

/* ---------- group tests: planned for a lesson, taken online (backend/app/modules/assessment/sessions.py) ---------- */
export interface TestSession {
  id: number
  test_id: number
  title: string
  kind: TestKind
  group_id: number
  group_name: string
  lesson_id: number | null
  lesson_at: string | null
  status: 'planned' | 'running' | 'finished'
  time_limit_min: number
  started_at: string | null
  ends_at: string | null
  finished_at: string | null
  /** the open link /test/{token}: no account, the pupil picks his name */
  token: string | null
  /** owner 18.12.2026: 1 = Grammar + Vocabulary, 2 = the rest, null = the whole test; chosen students for a make-up */
  day?: number | null
  part_ids?: string[] | null
  student_ids?: number[] | null
  student_names?: string[]
}

export interface SessionRow {
  student_id: number
  full_name: string
  has_login: boolean
  status: 'none' | 'in_progress' | 'void' | 'done' | 'needs_review' | 'partial'
  /** times the pupil left the page; away now */
  leaves?: number
  away?: boolean
  part_score?: number | null
  answered: number
  score: number | null
  /** checked and below the threshold of the test's kind */
  low?: boolean
  percent?: number | null
  duration_sec: number | null
  voided_at: string | null
  restores: number
  place: number | null
  attempt_id: number | null
}

export interface SessionBoard extends TestSession {
  max_score: number
  questions: number
  /** progress 67, final 60 (of 100); none for other tests */
  threshold?: number | null
  low?: number
  checked?: number
  now: string
  can_run: boolean
  can_delete?: boolean
  rows: SessionRow[]
  /** a staged test: the sum of its stages plus a few minutes */
  suggested_min: number | null
}

export const sessionsApi = {
  list: (p: { group_id?: number; active?: boolean } = {}) => http.get<TestSession[]>(`/test-sessions${qs(p)}`),
  plan: (body: { group_id: number; test_id: number; lesson_id: number | null; day?: number | null; student_ids?: number[] | null }) => http.post<TestSession>('/test-sessions', body, { silent: true }),
  remove: (id: number) => http.delete<void>(`/test-sessions/${id}`),
  get: (id: number) => http.get<SessionBoard>(`/test-sessions/${id}`, { silent: true }),
  start: (id: number, time_limit_min: number) => http.post<SessionBoard>(`/test-sessions/${id}/start`, { time_limit_min }),
  finish: (id: number) => http.post<SessionBoard>(`/test-sessions/${id}/finish`),
  restore: (id: number, student_id: number) => http.post<SessionBoard>(`/test-sessions/${id}/restore`, { student_id }),
  count: (id: number, student_id: number) => http.post<SessionBoard>(`/test-sessions/${id}/count`, { student_id }),
}

/** The open stage as the taker sees it (a test without stages is one stage); `ends_at` is the end of the whole test */
export interface TestStage {
  id: string
  section: string | null
  title: string | null
  hint: string | null
  minutes: number | null
  text_title: string | null
  text: string | null
  audio: string | null
  words: string[] | null
  seconds: number | null
  index: number
  total: number
  ends_at: string | null
  nav: { index: number; section: string | null; title: string | null; count: number; done: number }[]
  questions: (PublicQuestion & { points: number })[]
  draft: Record<string, number[] | string | { video: string }>
}
export interface TestOutline { stages: { section: string | null; title: string | null; minutes: number }[]; minutes: number; camera: boolean }

/** What the person sees while taking a test: one question (plain test) or one stage (staged test), never the keys */
export interface MyTestState {
  id: number
  title: string
  status: 'planned' | 'running' | 'finished'
  ends_at: string | null
  now: string
  time_limit_min: number
  attempt: { id: number; status: 'in_progress' | 'void' | 'done' | 'needs_review' | 'partial'; leaves?: number; free_leaves?: number; position: number; total: number; score: number | null; max_score: number | null; duration_sec: number | null } | null
  question: PublicQuestion | null
  outline?: TestOutline
  stage?: TestStage | null
  trial?: boolean
}
export interface TestStep { goto?: number; finish?: boolean }
export type StageAnswers = Record<string, number[] | string | null>

const videoForm = (question_id: number, file: Blob, extra: Record<string, string> = {}) => {
  const f = new FormData()
  for (const [k, v] of Object.entries(extra)) f.append(k, v)
  f.append('question_id', String(question_id))
  f.append('file', file, file.type.includes('mp4') ? 'answer.mp4' : 'answer.webm')
  return f
}

export const myTestsApi = {
  list: (student_id: number) => http.get<{ id: number; title: string; status: string; ends_at: string | null; my_status: string | null }[]>(`/portal/tests?student_id=${student_id}`, { silent: true }),
  state: (id: number, student_id: number) => http.get<MyTestState>(`/portal/tests/${id}?student_id=${student_id}`, { silent: true }),
  begin: (id: number, student_id: number) => http.post<MyTestState>(`/portal/tests/${id}/begin`, { student_id }, { silent: true }),
  answer: (id: number, body: { student_id: number; question_id: number; answer: number[] | string }) => http.post<MyTestState>(`/portal/tests/${id}/answer`, body, { silent: true }),
  save: (id: number, body: { student_id: number; part_id: string; answers: StageAnswers; goto?: number; finish?: boolean }) => http.post<MyTestState>(`/portal/tests/${id}/save`, body, { silent: true }),
  video: (id: number, student_id: number, question_id: number, file: Blob) => http.post<MyTestState>(`/portal/tests/${id}/video`, videoForm(question_id, file, { student_id: String(student_id) }), { silent: true }),
  leave: (id: number, student_id: number) => http.post<MyTestState>(`/portal/tests/${id}/leave`, { student_id }, { silent: true, keepalive: true }),
}

/** An open group test by link: no account, the pupil picks his name; his browser holds the key of the attempt */
export interface OpenTest {
  title: string
  group_name: string
  status: 'planned' | 'running' | 'finished'
  students: { id: number; full_name: string; status: string | null }[]
}
export const openTestApi = {
  get: (token: string) => http.get<OpenTest>(`/public/group-tests/${token}`, { silent: true, auth: false }),
  begin: (token: string, student_id: number, key?: string | null) => http.post<{ key: string; state: MyTestState }>(`/public/group-tests/${token}/begin`, { student_id, key: key ?? null }, { silent: true, auth: false }),
  state: (token: string, who: { student_id: number; key: string }) => http.post<MyTestState>(`/public/group-tests/${token}/state`, who, { silent: true, auth: false }),
  answer: (token: string, body: { student_id: number; key: string; question_id: number; answer: number[] | string }) => http.post<MyTestState>(`/public/group-tests/${token}/answer`, body, { silent: true, auth: false }),
  save: (token: string, body: { student_id: number; key: string; part_id: string; answers: StageAnswers; goto?: number; finish?: boolean }) => http.post<MyTestState>(`/public/group-tests/${token}/save`, body, { silent: true, auth: false }),
  video: (token: string, who: { student_id: number; key: string }, question_id: number, file: Blob) => http.post<MyTestState>(`/public/group-tests/${token}/video`, videoForm(question_id, file, { student_id: String(who.student_id), key: who.key }), { silent: true, auth: false }),
  leave: (token: string, who: { student_id: number; key: string }) => http.post<MyTestState>(`/public/group-tests/${token}/leave`, who, { silent: true, auth: false, keepalive: true }),
}

/** «Тестовый режим»: a staff member takes a staged test as a student would */
export const trialApi = {
  outline: (testId: number) => http.get<TestOutline & { title: string }>(`/tests/${testId}/outline`, { silent: true }),
  begin: (testId: number) => http.post<MyTestState>(`/tests/${testId}/trial`, undefined, { silent: true }),
  state: (id: number) => http.get<MyTestState>(`/test-trials/${id}`, { silent: true }),
  save: (id: number, body: { part_id: string; answers: StageAnswers; goto?: number; finish?: boolean }) => http.post<MyTestState>(`/test-trials/${id}/save`, body, { silent: true }),
  video: (id: number, question_id: number, file: Blob) => http.post<MyTestState>(`/test-trials/${id}/video`, videoForm(question_id, file), { silent: true }),
  leave: (id: number) => http.post<MyTestState>(`/test-trials/${id}/leave`, undefined, { silent: true, keepalive: true }),
  restore: (id: number) => http.post<MyTestState>(`/test-trials/${id}/restore`, undefined, { silent: true }),
  list: (testId: number) => http.get<{ id: number; taker: string | null; status: string; score: number; duration_sec: number | null; finished_at: string | null }[]>(`/tests/${testId}/trials`, { silent: true }),
}

/** Checking an attempt: every answer against the key, writing and speaking marked by hand */
export interface AttemptItem { id: number; kind: QuestionKind; text: string; points: number; answer: string | null; right: boolean | null; key: string | null; mark: number | null; video: boolean; can_mark?: boolean }
export interface AttemptDetail {
  id: number
  test_id: number
  title: string
  taker: string | null
  student_id: number | null
  trial: boolean
  status: string
  auto_score: number
  manual_score: number | null
  score: number
  max_score: number
  duration_sec: number | null
  finished_at: string | null
  parts: { id: string | null; section: string | null; title: string | null; score: number; max: number; items: AttemptItem[] }[]
}
export const attemptsApi = {
  detail: (id: number) => http.get<AttemptDetail>(`/attempts/${id}/detail`),
  marks: (id: number, marks: Record<string, number>) => http.put<AttemptDetail>(`/attempts/${id}/marks`, { marks }),
  video: (id: number, questionId: number) => blob(`/attempts/${id}/video/${questionId}`),
}
