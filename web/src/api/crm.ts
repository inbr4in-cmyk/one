import { blob, http, qs } from './http'

/** Built-in codes; the school can add its own (s1, s2…) on the Справочники page, so any string is possible. */
export type LeadSource = string
export const LEAD_SOURCES: LeadSource[] = ['instagram', 'whatsapp', 'qr', 'site', 'referral', 'walk_in', 'sales', 'return']

export interface Stage {
  id: number
  code: string
  name: string
  color: string
  order: number
  is_won: boolean
  is_lost: boolean
  stale_after_hours?: number | null
  /** hours the manager has to work a lead on this stage, then every manager sees it */
  work_hours?: number | null
  /** what to do on this stage, shown under the column's name */
  hint?: string | null
  /** built-in: renamed and recoloured, never removed */
  system?: boolean
}

export interface StageIn {
  name: string
  color: string
  stale_after_hours: number | null
  work_hours?: number | null
  hint?: string | null
}

export interface Pipeline {
  id: number
  code: string
  name: string
  stages: Stage[]
}

export interface NotLeadRow { id: number; name: string | null; phone: string | null; channel: string | null; username: string | null; by: string | null; created_at: string }

export interface Lead {
  id: number
  full_name: string
  phone: string | null
  age: number | null
  parent_name: string | null
  parent_phone: string | null
  /** null: a lead from Instagram/WhatsApp whose branch is not picked yet */
  branch_id: number | null
  pipeline_id: number
  stage_id: number
  stage_changed_at: string
  source: LeadSource
  owner_id: number | null
  owner_name: string | null
  assignee_id: number | null
  student_id: number | null
  level_id: number | null
  placement_score: number | null
  trial_lesson_id: number | null
  trial_at: string | null
  trial_teacher?: string | null
  lost_reason: string | null
  lost_kind?: LostKind | null
  next_action_at: string | null
  buy_on?: string | null
  /** the Meta campaign the lead came from: by the code in the first message, auto or picked by hand */
  ad_campaign_id?: string | null
  ad_creative_id?: number | null
  ad_creative_how?: string | null
  ad_campaign_how?: 'code' | 'auto' | 'manual' | null
  /** a «таргет» lead without a campaign: it stays on «Новая заявка» */
  needs_campaign?: boolean
  last_activity_at: string | null
  notes: string | null
  is_hot: boolean
  no_write?: boolean
  touches?: number
  birth_date?: string | null
  child_name?: string | null
  no_greet?: boolean
  gift_until?: string | null
  created_at: string
  /** the client wrote last, nobody answered */
  unanswered?: boolean
  /** client messages nobody opened yet */
  unread?: number
  /** the manager missed the deadline: any manager may take the lead */
  free?: boolean
  last_note?: string | null
  last_note_at?: string | null
  stale: boolean
  waiting_min: number | null
  channel: string | null
  conversation_id: number | null
  existing_student?: { id: number; full_name: string } | null
  can_edit?: boolean
  assignee_name?: string | null
  /** in the «Архив» column */
  archived_at?: string | null
  /** the nearest open task on the lead */
  task?: { id: number; title: string; due_at: string | null; overdue: boolean } | null
  /** an open lead with no task */
  needs_task?: boolean
}

export interface LeadTask {
  id: number
  title: string
  due_at: string | null
  daily: boolean
  done: boolean
  done_at: string | null
  assignee_id: number | null
  assignee_name: string | null
  lead: { id: number; full_name: string; stage_name: string | null; stage_color: string | null }
}
export interface LeadTaskIn { title: string; due_at: string; daily?: boolean }
export interface TaskBoard {
  tasks: LeadTask[]
  done: LeadTask[]
  no_task: LeadTask['lead'][]
  no_task_total: number
  wide: boolean
  people: { id: number; full_name: string }[]
}

export interface BoardColumn {
  stage: Stage
  total: number
  leads: Lead[]
}

export interface Board {
  pipeline: { id: number; code: string; name: string }
  columns: BoardColumn[]
}

export interface StudentLeads { items: { lead: Lead; stage_name: string | null; events: LeadEvent[] }[]; hidden: number }
export interface LeadEvent {
  id: number
  at: string
  kind: string
  text: string | null
  actor_id: number | null
  actor_name?: string | null
  meta: Record<string, unknown>
}

export interface LeadDetails {
  lead: Lead
  events: LeadEvent[]
  tests: { id: number; score: number; level_id: number | null; at: string | null }[]
}

export interface LeadIn {
  full_name: string
  phone?: string | null
  branch_id: number
  source: LeadSource
  age?: number | null
  parent_name?: string | null
  parent_phone?: string | null
  level_id?: number | null
  notes?: string | null
  /** YYYY-MM-DD: the day the person got in touch, up to 31 days back */
  contacted_on?: string | null
}

export type StageLevel = 'edit' | 'own' | 'view' | 'none'
export interface StageAccess {
  stages: { id: number; name: string; code: string }[]
  users: { id: number; full_name: string; roles: string[]; can_edit: boolean; locked: boolean }[]
  cells: Record<string, StageLevel>
}

/** Reasons of a refusal (owner, 28.11.2026); the names are in i18n `crm.lostKind`. */
export const LOST_KINDS = ['far', 'other_city', 'online', 'expensive', 'time', 'competitor', 'not_now', 'no_answer', 'not_client'] as const
/** `other` is only on refusals entered before 11.12.2026: it is shown, never offered. */
export type LostKind = (typeof LOST_KINDS)[number] | 'other'

export interface Funnel {
  new: number
  contacted: number
  trial_booked: number
  trial_done: number
  paid: number
  lost: number
  conversion: number
}

export interface Analytics {
  period: [string, string]
  total: Funnel
  by_source: Record<string, Funnel>
  by_owner: (Funnel & { user_id: number | null; name: string | null })[]
  by_branch: Record<string, Funnel>
  lost_reasons: Record<string, number>
  lost_kinds?: { code: LostKind; name: string; count: number }[]
  stages: { id: number; code: string; name: string; color: string; is_won: boolean; is_lost: boolean }[]
  /** leads of the period that were on each stage, in the order of `stages` */
  stage_counts: number[]
  managers: { user_id: number | null; name: string | null; total: number; counts: number[] }[]
}

/** A free window of a teacher for an individual trial (the room is picked by the server). */
export interface TrialSlot {
  starts_at: string
  ends_at: string
  room_id: number
  room_name: string
}

export interface TaskSummary { wide: boolean; today: number; overdue: number; no_task: number; new_today: number; new_yesterday: number }

export const leadTasksApi = {
  summary: (branch_id?: number | null) => http.get<TaskSummary>(`/crm/tasks/summary${qs({ branch_id })}`, { silent: true }),
  board: (p: { box: 'mine' | 'all'; branch_id?: number | null; user_id?: number | null; q?: string }) => http.get<TaskBoard>(`/crm/tasks${qs(p)}`),
  ofLead: (leadId: number) => http.get<LeadTask[]>(`/crm/leads/${leadId}/tasks`),
  add: (leadId: number, body: LeadTaskIn) => http.post<LeadTask>(`/crm/leads/${leadId}/tasks`, body),
  patch: (id: number, body: Partial<LeadTaskIn>) => http.patch<LeadTask>(`/crm/tasks/${id}`, body),
  done: (id: number, body: { result?: string | null; next?: LeadTaskIn | null }) =>
    http.post<{ done: LeadTask; next: LeadTask | null }>(`/crm/tasks/${id}/done`, body, { silent: true }),
}

export const crmApi = {
  pipelines: () => http.get<Pipeline[]>('/crm/pipelines'),
  studentLeads: (studentId: number) => http.get<StudentLeads>(`/crm/students/${studentId}/leads`),
  addStage: (pipelineId: number, body: StageIn) => http.post<Stage>(`/crm/pipelines/${pipelineId}/stages`, body),
  editStage: (id: number, body: StageIn) => http.patch<Stage>(`/crm/stages/${id}`, body),
  orderStages: (pipelineId: number, ids: number[]) => http.put<Stage[]>(`/crm/pipelines/${pipelineId}/order`, { stage_ids: ids }),
  archiveStage: (id: number) => http.post<void>(`/crm/stages/${id}/archive`),
  board: (p: { pipeline: string; branch_id?: number | null; source?: string; owner_id?: number | null; q?: string }) =>
    http.get<Board>(`/crm/board${qs(p)}`),
  create: (body: LeadIn) => http.post<Lead>('/crm/leads', body),
  get: (id: number) => http.get<LeadDetails>(`/crm/leads/${id}`),
  patch: (id: number, body: Partial<LeadIn> & { is_hot?: boolean; next_action_at?: string | null; buy_on?: string | null; branch_id?: number; assignee_id?: number; ad_campaign_id?: string | null; ad_creative_id?: number | null; no_write?: boolean; birth_date?: string | null; child_name?: string | null; no_greet?: boolean }) =>
    http.patch<Lead>(`/crm/leads/${id}`, body),
  stage: (id: number, stage_id: number, lost?: { kind: LostKind; note: string } | null, silent = false) =>
    http.post<Lead>(`/crm/leads/${id}/stage`, { stage_id, lost_kind: lost?.kind, lost_reason: lost?.note }, { silent }),
  lostReason: (id: number, lost_kind: LostKind, lost_reason: string | null) => http.post<Lead>(`/crm/leads/${id}/lost-reason`, { lost_kind, lost_reason }),
  event: (id: number, body: { kind: 'call' | 'note' | 'meeting'; text: string; result?: string | null }) =>
    http.post<LeadEvent>(`/crm/leads/${id}/events`, body),
  trialSlots: (teacher_id: number, branch_id: number, day: string, minutes: number) =>
    http.get<TrialSlot[]>(`/crm/trial-slots${qs({ teacher_id, branch_id, day, minutes })}`),
  trialIndividual: (id: number, body: { teacher_id: number; branch_id: number; starts_at: string; minutes: number }) =>
    http.post<Lead>(`/crm/leads/${id}/trial-individual`, body),
  removeEvent: (id: number, eventId: number) => http.delete<null>(`/crm/leads/${id}/events/${eventId}`, { silent: true }),
  removeTrial: (id: number) => http.delete<Lead>(`/crm/leads/${id}/trial`, { silent: true }),
  trial: (id: number, lesson_id: number, notify = true) => http.post<Lead>(`/crm/leads/${id}/trial`, { lesson_id, notify }),
  convert: (id: number) => http.post<{ student_id: number }>(`/crm/leads/${id}/convert`, { create_account: true }),
  stageAccess: () => http.get<StageAccess>('/crm/stage-access'),
  setStageAccess: (user_id: number, stage_id: number, level: StageLevel) => http.put<null>('/crm/stage-access', { user_id, stage_id, level }, { silent: true }),
  linkStudent: (id: number, student_id: number) => http.post<{ student_id: number }>(`/crm/leads/${id}/link-student`, { student_id }),
  archive: (id: number) => http.post<null>(`/crm/leads/${id}/archive`),
  restore: (id: number, stage_id?: number | null) => http.post<Lead>(`/crm/leads/${id}/restore`, { stage_id: stage_id ?? null }),
  staff: (id: number) => http.post<null>(`/crm/leads/${id}/staff`, {}),
  studentSearch: (q: string) => http.get<{ id: number; full_name: string; branch_id: number; status: string; level_id: number | null }[]>(`/crm/student-search${qs({ q })}`),
  notLeads: () => http.get<NotLeadRow[]>('/crm/not-leads'),
  deleteNotLead: (id: number) => http.delete<null>(`/crm/not-leads/${id}`),
  analytics: (p: { date_from?: string; date_to?: string; branch_id?: number | null; manager_id?: number | null; source?: string | null }) =>
    http.get<Analytics>(`/crm/analytics${qs(p)}`),
}

/** «Откуда узнал»: built-in and the school's own sources */
export interface SourceItem { code: string; name: string; system: boolean; builtin: boolean; hidden: boolean }
export const sourcesApi = {
  list: () => http.get<SourceItem[]>('/crm/sources', { silent: true }),
  add: (name: string) => http.post<SourceItem>('/crm/sources', { name }),
  rename: (code: string, name: string) => http.patch<SourceItem>(`/crm/sources/${code}`, { name }),
  archive: (code: string) => http.post<void>(`/crm/sources/${code}/archive`, {}),
  target: () => http.get<TargetCfg>('/crm/target', { silent: true }),
  saveTarget: (v: TargetCfg) => http.put<TargetCfg>('/crm/target', v),
}
/** «Шаблоны таргета»: an ad's ready first message → this source */
export interface TargetCfg { source: string | null; phrases: string[] }

export interface PhoneCallRow {
  id: number
  started_at: string
  incoming: boolean
  answered: boolean
  status: 'answered' | 'missed' | 'busy' | 'voicemail' | 'out' | 'out_missed'
  /** a missed call: has anybody reached the client since; null for an answered or an outgoing one */
  called_back: boolean | null
  has_record?: boolean
  waitsec: number
  billsec: number
  phone: string | null
  employee: string | null
  internal: string | null
  line: string | null
  lead: { id: number; name: string | null } | null
  student: { id: number; name: string | null } | null
}
export interface CallsPage { date_from: string; date_to: string; total: number; limit: number; offset: number; stats: { all: number; answered: number; missed: number; waiting: number; outgoing: number }; items: PhoneCallRow[] }
export const callsApi = {
  list: (p: { date_from: string; date_to: string; kind: 'all' | 'missed' | 'answered' | 'waiting' | 'outgoing'; q?: string | null; limit: number; offset: number }) =>
    http.get<CallsPage>(`/crm/calls${qs(p)}`),
  /** the recording of a talk: by the call's id (list of calls) or its Binotel id (a lead's history) */
  record: (p: { call_id?: number; ext?: string }) => blob(`/crm/calls/record${qs(p)}`),
}

export interface AdCampaignPick { id: string; name: string; branch_id: number | null; code: string | null; idle: boolean }
export const adCampaignsApi = {
  list: () => http.get<AdCampaignPick[]>('/crm/ad-campaigns', { silent: true }),
}

/** «Недожатые» and repeated touches (owner's ТЗ 26.12.2026) */
export interface UnderdoneRow {
  id: number; full_name: string; phone: string | null; branch_id: number | null; source: string; stage_id: number; stage_name: string | null
  stage_color: string | null; lost: boolean; manager: string | null; last_text: string | null; last_dir: 'in' | 'out' | null
  conversation_id: number | null; last_contact_at: string; days_silent: number; touches: number; no_write: boolean
  task: { title: string; due_at: string | null } | null
}
export type UnderdoneFilter = { days?: number | null; show_lost?: boolean; branch_id?: number | null; manager_id?: number | null; source?: string | null; stage_id?: number | null; no_task?: boolean; q?: string | null }
export interface TouchCfg { enabled: boolean; branch_ids: number[]; days: number[]; ai: boolean; texts: Record<string, { ru: string; kk: string }>; defaults?: Record<string, { ru: string; kk: string }>; can_edit?: boolean }
export const underdoneApi = {
  list: (p: UnderdoneFilter) => http.get<{ summary: { total: number; no_task: number; silent3: number }; items: UnderdoneRow[]; more: number; phones: boolean }>(`/crm/underdone${qs(p)}`),
  phones: (p: UnderdoneFilter) => http.get<{ phones: string[] }>(`/crm/underdone/phones${qs(p)}`),
  tasks: (lead_ids: number[], title: string, due_at: string) => http.post<{ made: number }>('/crm/underdone/tasks', { lead_ids, title, due_at }),
  settings: () => http.get<TouchCfg>('/crm/touches/settings'),
  save: (b: TouchCfg) => http.put<TouchCfg>('/crm/touches/settings', b),
}
export interface WhenWrite { grid: { n: number; lost: number }[][]; total: { chats: number; calls: number; lost: number } }
export const whenWriteApi = {
  get: (p: { date_from: string; date_to: string; branch_id?: number | null; channel: string }) => http.get<WhenWrite>(`/crm/when-write${qs(p)}`),
}
