import { download, http, qs } from './http'

/** «Найм» (owner's ТЗ 24.12.2026): vacancies, the funnel, the candidate's card, interviews, the hire, HR documents. */
export type StageKind = 'work' | 'won' | 'lost' | 'reserve'
export interface HireStage { id: number; code: string; name: string; sort: number; hang_hours: number | null; kind: StageKind; teacher_only: boolean }
export interface HireForm { name: string; criteria: { name: string; weight: number }[] }
export interface HireRights { view: boolean; edit: boolean; vacancies: boolean; decide: boolean; pii: boolean; hire: boolean; docs: boolean; owner: boolean }
export interface HireMeta {
  stages: HireStage[]; sources: string[]; roles: { id: number; name: string; code: string }[]; forms: Record<string, HireForm>
  reject_reasons: string[]; hire_fields: string[]; doc_kinds: Record<string, string>; rights: HireRights
}
export type PayScheme = 'rates' | 'salary' | 'both'
export interface VacancyIn {
  title: string; role_id: number | null; branch_ids: number[]; headcount: number; need_by: string | null; employment: string | null
  schedule: string | null; pay_scheme: PayScheme; salary: number; salary_text: string | null; requirements: string | null; duties: string | null
  conditions: string | null; ad_ru: string | null; ad_kk: string | null; owner_id: number | null; interviewer_ids: number[]; form_code: string | null
  course_ids: number[]; mentor_id: number | null; intern_days: number; hh_publish: boolean; hh_url: string | null
  status: 'draft' | 'open' | 'paused' | 'closed'
}
export interface Vacancy extends VacancyIn {
  id: number; role: string | null; role_code: string | null; owner: string | null; mentor: string | null
  interviewers: { id: number; name: string | null }[]; days_open: number | null; counts: Record<string, number>; created_at: string
}
export interface CandidateShort {
  id: number; full_name: string; phone: string | null; stage_id: number; vacancy_id: number | null; vacancy: string | null; branch_id: number | null
  source: string; owner: string | null; owner_id: number | null; score: number | null; tags: string[]; stage_changed_at: string; hanging: boolean
  salary_expect: string | null; created_at: string; employment_status: 'onboarding' | 'working' | null; lost_reason: string | null
}
export interface Answer { name: string; weight: number; score: number | null; comment?: string | null }
export interface HireScore { user_id: number; user: string | null; total: number; verdict: 'yes' | 'no' | 'maybe'; comment: string | null; answers: Answer[]; mine: boolean }
export interface HireInterview {
  id: number; kind: 'interview' | 'demo'; starts_at: string; minutes: number; branch_id: number | null; room_id: number | null; online_url: string | null
  status: 'planned' | 'done' | 'cancelled'; interviewers: { id: number; name: string | null }[]; form_code: string; scores: HireScore[]
}
export interface Offer {
  role_id: number; branch_id: number; position: string; pay_scheme: PayScheme; salary: number; start: string; intern_days: number
  probation: string | null; probation_months?: number | null; terms?: Record<string, string>; contract?: string | null
  note: string | null; role?: string; status?: 'asked' | 'approved' | 'declined' | 'sent' | 'cancelled'; owner_note?: string | null
}
export interface Candidate extends CandidateShort {
  full: boolean; email: string | null; birth_date: string | null; district: string | null; languages: string[]; english_claimed: string | null
  english_test: string | null; education: { place: string; what: string; years: string }[]
  experience: { place: string; role: string; period: string; note: string }[]; certificates: string | null; schedule_pref: string | null
  ready_from: string | null; consent_at: string | null; consent_source: string | null; referrer: string | null; referrer_id: number | null
  lost_note: string | null; reserve_role_id: number | null; offer: Offer | null; user_id: number | null; mentor_id: number | null; mentor: string | null
  intern_from: string | null; intern_until: string | null; intern_result: string | null; hired_at: string | null; teacher_vacancy: boolean
  vacancy_role_id: number | null; vacancy_branch_ids: number[]; hire_data: Record<string, boolean> | null
  files: { id: number; name: string; kind: string; url: string | null; created_at: string }[]; interviews: HireInterview[]
  events: { id: number; at: string; kind: string; text: string | null; actor: string | null }[]
  duplicates: { kind: 'candidate' | 'staff' | 'student'; id: number; name: string; archived: boolean }[]
  docs: { id: number; kind: string; number: string; status: string }[]; forms: Record<string, HireForm>
}
export interface CandidateIn {
  full_name: string; phone?: string | null; email?: string | null; birth_date?: string | null; district?: string | null; languages?: string[]
  english_claimed?: string | null; english_test?: string | null; education?: Candidate['education']; experience?: Candidate['experience']
  certificates?: string | null; salary_expect?: string | null; schedule_pref?: string | null; ready_from?: string | null; consent?: boolean
  consent_source?: string | null; vacancy_id?: number | null; branch_id?: number | null; source?: string; referrer_id?: number | null
  owner_id?: number | null; tags?: string[]; force?: boolean
}
export interface HrDoc {
  id: number; kind: string; kind_name: string; number: string; doc_date: string | null; status: 'waiting' | 'ready' | 'signed' | 'void'
  employee: string; position: string; branch_id: number | null; user_id: number | null; candidate_id: number | null; missing: string[]
  has_scan: boolean; void_reason: string | null; signed_at: string | null; has_template: boolean
  template: string | null; template_title: string | null
}
export interface HireTemplate { version: number; file: string; name: string; uploaded_at: string; fields?: string[]; code?: string; title?: string }
export type TermKind = 'text' | 'number' | 'date'
export interface ContractList { items: { code: string; title: string; terms: string[] }[]; pick: string | null; default: boolean }
export interface HireSettings {
  reject_reasons: string[]; forms: Record<string, HireForm>; messages: Record<string, string>; hire_fields: string[]
  numbering: Record<string, string>; retention_days: number; hire_by_branch_admin: boolean
  templates: Record<string, HireTemplate | null>; fields: string[]; contracts: HireTemplate[]; terms: Record<string, TermKind>
  employer: { document: string; reg: string }
}
export interface HireIn {
  role_ids: number[]; branch_ids: number[]; position: string; start: string; pay_scheme: PayScheme; salary: number
  face_person_id: number | null; hire_data: Record<string, string>; password?: string | null; probation?: string | null
  probation_months?: number | null; contract?: string | null; terms?: Record<string, string>
}

const up = (file: File, extra: Record<string, string> = {}) => {
  const fd = new FormData()
  fd.append('file', file)
  for (const [k, v] of Object.entries(extra)) fd.append(k, v)
  return fd
}

export const hiringApi = {
  meta: () => http.get<HireMeta>('/hiring/meta', { silent: true }),
  summary: () => http.get<{ open: number; new: number; today: number; to_sign: number }>('/hiring/summary', { silent: true }),
  vacancies: (status?: string) => http.get<Vacancy[]>(`/hiring/vacancies${qs({ status })}`),
  createVacancy: (b: VacancyIn) => http.post<Vacancy>('/hiring/vacancies', b),
  saveVacancy: (id: number, b: VacancyIn) => http.put<Vacancy>(`/hiring/vacancies/${id}`, b),
  reserve: (id: number) => http.get<{ id: number; full_name: string; score: number | null; lost_reason: string | null }[]>(`/hiring/vacancies/${id}/reserve`),
  candidates: (p: { vacancy_id?: number | null; branch_id?: number | null; q?: string; archived?: boolean }) =>
    http.get<CandidateShort[]>(`/hiring/candidates${qs(p)}`),
  check: (phone: string, email: string) => http.post<Candidate['duplicates']>('/hiring/candidates/check', { phone, email }, { silent: true }),
  create: (b: CandidateIn) => http.post<Candidate>('/hiring/candidates', b, { silent: true }),
  get: (id: number) => http.get<Candidate>(`/hiring/candidates/${id}`),
  update: (id: number, b: Partial<CandidateIn>) => http.patch<Candidate>(`/hiring/candidates/${id}`, b),
  move: (id: number, stage_id: number) => http.post<Candidate>(`/hiring/candidates/${id}/stage`, { stage_id }),
  comment: (id: number, text: string) => http.post<Candidate>(`/hiring/candidates/${id}/comment`, { text }),
  upload: (id: number, file: File, kind = 'resume') => http.post<Candidate>(`/hiring/candidates/${id}/files`, up(file, { kind })),
  dropFile: (id: number, fid: number) => http.delete<Candidate>(`/hiring/candidates/${id}/files/${fid}`),
  archive: (id: number) => http.post<{ archived: boolean }>(`/hiring/candidates/${id}/archive`),
  interview: (id: number, b: { kind: string; starts_at: string; minutes: number; branch_id: number | null; room_id: number | null; online_url: string | null; interviewer_ids: number[]; force?: boolean }) =>
    http.post<Candidate>(`/hiring/candidates/${id}/interviews`, b, { silent: true }),
  patchInterview: (iid: number, b: { status?: string }) => http.patch<Candidate>(`/hiring/interviews/${iid}`, b),
  score: (iid: number, b: { form_code: string | null; answers: Answer[]; verdict: string; comment: string | null }) =>
    http.put<Candidate>(`/hiring/interviews/${iid}/score`, b),
  message: (id: number, kind: string, lang: string) => http.get<{ text: string; wa: string | null }>(`/hiring/candidates/${id}/message${qs({ kind, lang })}`),
  reject: (id: number, b: { reason: string; note: string | null; reserve: boolean; reserve_role_id: number | null }) => http.post<Candidate>(`/hiring/candidates/${id}/reject`, b),
  offer: (id: number, b: Offer) => http.post<Candidate>(`/hiring/candidates/${id}/offer`, b),
  approve: (id: number, approve: boolean, note: string | null) => http.post<Candidate>(`/hiring/candidates/${id}/offer/approve`, { approve, note }),
  offerSent: (id: number) => http.post<Candidate>(`/hiring/candidates/${id}/offer/sent`),
  intern: (id: number, b: { mentor_id: number; days: number; start: string | null; password: string | null }) => http.post<Candidate>(`/hiring/candidates/${id}/intern`, b),
  internResult: (id: number, text: string) => http.post<{ ok: boolean }>(`/hiring/candidates/${id}/intern-result`, { text }),
  progress: (id: number) => http.get<{ courses: { id: number; title: string; total: number; done: number }[] }>(`/hiring/intern/progress/${id}`, { silent: true }),
  facePeople: (branch_id: number) => http.get<{ id: number; name: string; device_id: string }[]>(`/hiring/face-people${qs({ branch_id })}`, { silent: true }),
  hire: (id: number, b: HireIn) => http.post<Candidate>(`/hiring/candidates/${id}/hire`, b),
  contracts: (p: { cid?: number; position?: string }) => http.get<ContractList>(`/hiring/contracts${qs(p)}`, { silent: true }),
  terms: (id: number, b: { contract?: string | null; probation_months?: number | null; terms: Record<string, string> }) =>
    http.put<Candidate>(`/hiring/candidates/${id}/terms`, b),
  hireData: (id: number, b: { doc?: string | null; iin?: string | null; address?: string | null; iban?: string | null }) => http.put<{ ok: boolean }>(`/hiring/candidates/${id}/hire-data`, b),
  docs: (p: { kind?: string; status?: string } = {}) => http.get<HrDoc[]>(`/hiring/docs${qs(p)}`),
  pdf: (d: HrDoc | { id: number; number: string }) => download(`/hiring/docs/${d.id}/pdf`, `${d.number}.pdf`),
  scan: (d: HrDoc) => download(`/hiring/docs/${d.id}/scan`, `${d.number}-scan`),
  uploadScan: (id: number, file: File) => http.post<HrDoc>(`/hiring/docs/${id}/scan`, up(file)),
  voidDoc: (id: number, reason: string) => http.post<HrDoc>(`/hiring/docs/${id}/void`, { reason }),
  settings: () => http.get<HireSettings>('/hiring/settings'),
  saveSettings: (b: Partial<HireSettings>) => http.put<HireSettings>('/hiring/settings', b),
  template: (kind: string, file: File, code?: string, title?: string) =>
    http.post<HireTemplate>(`/hiring/templates/${kind}`, up(file, code ? { code, title: title || '' } : {})),
  dropTemplate: (code: string) => http.delete<{ ok: boolean }>(`/hiring/templates/labour_contract/${code}`),
}

/** hh.kz (owner 27.12.2026): owner only; the secret and the tokens never come back. */
export interface HhAnswer { invite: boolean; reject: boolean; invite_text: string; reject_text: string }
export interface HhState {
  client_id: string; secret_set: boolean; connected: boolean; employer_id: string | null; employer_name: string | null; manager: string | null
  last_poll: string | null; last_error: string | null; redirect_uri: string; answer: HhAnswer
  vacancies: { id: number; title: string; hh_id: string | null; status: string }[]
}
export interface HhVacancy { id: string; name: string; area: string | null; url: string | null; responses: number | null }
export const hhApi = {
  state: () => http.get<HhState>('/hh'),
  save: (b: { client_id: string; client_secret?: string } & HhAnswer) => http.put<HhState>('/hh', b),
  connect: () => http.get<{ url: string }>('/hh/connect'),
  disconnect: () => http.post<HhState>('/hh/disconnect', {}),
  vacancies: () => http.get<HhVacancy[]>('/hh/vacancies'),
  link: (id: number, hh_id: string | null) => http.put<HhState>(`/hh/link/${id}`, { hh_id }),
  sync: () => http.post<{ added?: number; error?: string; state: HhState }>('/hh/sync', {}),
}
