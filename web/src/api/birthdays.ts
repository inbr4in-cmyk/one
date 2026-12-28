import { http, qs } from './http'

/** «Поздравления» (owner's ТЗ 26.12.2026): greetings to send in WhatsApp, upcoming birthdays, settings. */
export type BdKind = 'student' | 'parent' | 'gift_adult' | 'gift_parent'
export interface BdRecipient {
  key: string; who: 'student' | 'parent' | 'lead'; name: string; phone: string; kind: BdKind; lang: 'ru' | 'kk'
  texts: { ru: string; kk: string }; sent_at?: string | null; fail?: string | null
}
export interface BdCase {
  id: number; kind: 'student' | 'lead'; ref_id: number; day: string; group: 'current' | 'former' | 'lead'; name: string; late: boolean
  status: 'open' | 'done' | 'skipped'; branch: string | null; assignee: string | null; task_id: number | null; discount_until: string | null
  recipients: BdRecipient[]; chats: { user_id: number | null; who: string; status: string; why?: string }[]
}
export interface BdCfg {
  enabled: boolean; branch_ids: number[]; chats_current: boolean; task_current: boolean; task_former: boolean; task_lead: boolean
  chat_time: string; task_time: string; due_time: string; discount_pct: number; discount_days: number
  texts: Record<string, { ru?: string; kk?: string }>
}
export interface BdUpcoming { day: string; kind: 'student' | 'lead'; id: number; name: string; group: string; age: number | null }

export const birthdaysApi = {
  list: (p: { date_from?: string; date_to?: string; status?: string; case?: number }) =>
    http.get<{ items: BdCase[]; fails: string[] }>(`/birthdays${qs(p)}`),
  mark: (id: number, body: { key: string; sent: boolean; fail?: string | null }) => http.post<BdCase>(`/birthdays/${id}/mark`, body),
  upcoming: (days = 30) => http.get<{ items: BdUpcoming[] }>(`/birthdays/upcoming${qs({ days })}`, { silent: true }),
  missing: () => http.get<{ total: number; items: { id: number; name: string; branch_id: number | null }[] }>('/birthdays/missing', { silent: true }),
  settings: () => http.get<{ settings: BdCfg; defaults: Record<BdKind, { ru: string; kk: string }>; can_edit: boolean }>('/birthdays/settings', { silent: true }),
  save: (b: BdCfg) => http.put<{ settings: BdCfg }>('/birthdays/settings', b),
  test: (b: { kind: BdKind; lang: 'ru' | 'kk'; late: boolean }) => http.post<{ text: string }>('/birthdays/settings/test', b),
}
