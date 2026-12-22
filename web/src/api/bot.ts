import { http } from './http'

/** «Бот» (owner, 18.12.2026): the night bot for Instagram and WhatsApp. Owner only. */
export interface Pair { label: string; value: string }
export interface FaqItem { keys: string; ru: string; kk: string }
export type BotMode = 'off' | 'test' | 'on'
export interface BotConfig {
  mode: BotMode; channels: { instagram: boolean; whatsapp: boolean }; start: string; end: string; days: number[]
  max_replies: number; delay: number; effort: 'low' | 'medium' | 'high'; model: 'haiku' | 'sonnet' | 'opus'; prompt: string
  engine: 'faq' | 'ai'; faq: FaqItem[]; greet_ru: string; greet_kk: string; fallback_ru: string; fallback_kk: string
  flow: boolean; age_kids_ru: string; age_kids_kk: string; age_adult_ru: string; age_adult_kk: string
  only: string
  reminders: boolean; remind_ru: string; remind_kk: string; survey_url: string; survey_ru: string; survey_kk: string
  task_rules: TaskRule[]
}
export interface TaskRule { when: string; to: 'teacher' | 'admin' | 'manager' | 'methodist' }
export interface BotState { config: BotConfig; key_ready: boolean; ready: boolean; working_now: boolean; next_open: string; model: string }
export interface BotSessionRow {
  id: number; conversation_id: number; channel: string | null; lead_id: number | null; name: string | null; started_at: string
  last_at: string | null; replies: number; status: 'open' | 'done' | 'stopped'; summary: string | null; data: Pair[]
  task_id: number | null; error: boolean
}
export interface BotTestOut { text: string | null; data: Pair[]; summary: string | null; error: string | null }

export const botApi = {
  get: () => http.get<BotState>('/bot'),
  save: (c: BotConfig) => http.put<BotState>('/bot', c),
  test: (messages: { role: 'in' | 'out'; text: string }[]) => http.post<BotTestOut>('/bot/test', { messages }),
  sessions: () => http.get<BotSessionRow[]>('/bot/sessions', { silent: true }),
}
