import { http } from './http'

/** «ИИ-помощник» (owner, 22.12.2026): staff ask about the programme; the answers come from Claude with the asker's own rights. */
export interface AssistantState { ready: boolean; over_cap: boolean; model: string; daily: number }
export interface AssistantMsg { role: 'user' | 'assistant'; text: string }
export interface AssistantOut { text: string; reads: string[]; cost?: number | null }
export type AiModel = 'haiku' | 'sonnet' | 'opus'
export interface AiConfig { assistant_model: AiModel; month_cap_usd: number; assistant_daily: number }
export interface AiSettings {
  key: { set: boolean; where: 'settings' | 'server' | null; tail: string }
  config: AiConfig; spent: number; month: string
  usage: { month: string; bot?: number; assistant?: number; calls?: number }[]
}

export const assistantApi = {
  state: () => http.get<AssistantState>('/assistant'),
  chat: (messages: AssistantMsg[]) => http.post<AssistantOut>('/assistant/chat', { messages }),
  settings: () => http.get<AiSettings>('/ai/settings', { silent: true }),
  saveSettings: (c: AiConfig) => http.put<AiSettings>('/ai/settings', c),
  setKey: (key: string) => http.put<AiSettings>('/ai/key', { key }),
  delKey: () => http.delete<AiSettings>('/ai/key'),
}
