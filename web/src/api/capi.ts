import { http } from './http'

/** Meta Conversions API (owner, 24.12.2026): the owner's settings and the last events sent to Meta. */
export type CapiKind = 'lead' | 'trial_booked' | 'trial_done' | 'purchase'
export interface CapiConfig { enabled: boolean; dataset_id: string; test_code: string }
export interface CapiRow {
  id: number; kind: CapiKind; lead_id: number | null; lead: string | null; status: 'pending' | 'sent' | 'error'
  tries: number; error: string | null; value: number; event_time: string; sent_at: string | null
}
export interface CapiState {
  config: CapiConfig; since: string | null; token: { set: boolean; tail: string }; instagram: boolean
  stats: Record<CapiKind, { sent: number; pending: number; error: number }>; recent: CapiRow[]
}

export const capiApi = {
  state: () => http.get<CapiState>('/capi', { silent: true }),
  save: (c: CapiConfig) => http.put<CapiState>('/capi/settings', c),
  setToken: (token: string) => http.put<CapiState>('/capi/token', { token }),
  delToken: () => http.delete<CapiState>('/capi/token'),
  check: () => http.post<{ ok: boolean; error: string | null }>('/capi/check'),
  retry: () => http.post<CapiState & { retried: number }>('/capi/retry'),
}
