import { download, http, qs } from './http'

export interface AdTotals { spend: number; impressions: number; reach: number; clicks: number; link_clicks: number; results: number; ctr: number; cpc: number | null }
export interface AdsReport {
  /** the key is entered on the server; without it there is nothing to read */
  configured: boolean
  period: [string, string]
  /** the ad account's currency, e.g. USD */
  currency: string
  synced_at: string | null
  total: AdTotals
  /** leads of the period that came from Instagram and WhatsApp, and how many of them paid */
  crm: { leads: number; paid: number; cost_per_lead: number | null; cost_per_paid: number | null }
  days: (AdTotals & { day: string })[]
  campaigns: (AdTotals & { id: string; name: string })[]
}

export const adsApi = {
  report: (p: { date_from: string; date_to: string }) => http.get<AdsReport>(`/ads/report${qs(p)}`),
  sync: () => http.post<{ ok: boolean; rows?: number }>('/ads/sync'),
}

export interface AdSum { spend: number; impressions: number; clicks: number; results: number; cpl: number | null; spend_kzt?: number | null; cpl_kzt?: number | null }
export interface AdCrm { leads: number; trial_booked: number; trial_visited: number; paid: number; revenue: number | null }
export interface AdsDashboard {
  configured: boolean
  period: [string, string]
  prev: [string, string]
  days: 1 | 7 | 30
  currency: string
  /** tenge per one unit of the ad currency; null while not set */
  rate: number | null
  /** the day of the National Bank rate in use */
  rate_day?: string | null
  rate_source?: 'nbk' | 'manual' | null
  synced_at: string | null
  total: AdSum & { roas: number | null; revenue: number | null }
  prev_total: AdSum & { roas: number | null; revenue: number | null }
  crm: AdCrm
  crm_prev: AdCrm
  series: (AdSum & { day: string })[]
  by_day: (AdSum & { day: string })[]
  ages: { age: string; impressions: number; clicks: number; results: number; spend: number; share: number }[]
  campaigns: (AdSum & { id: string; name: string; ads?: (AdSum & { id: string; name: string; adset: string; ctr: number | null })[] })[]
}

export const adsDashApi = {
  get: (p: { day?: string; days: number }) => http.get<AdsDashboard>(`/ads/dashboard${qs(p)}`),
}

/** «Отчёт таргетолога» (owner's ТЗ, 20.12.2026) */
export type TrScreen = 'summary' | 'days' | 'campaigns' | 'settings'
export interface TrRow {
  spend_usd: number; spend: number; impressions: number; clicks: number; results: number; leads: number; targeted: number
  booked: number; visited: number; paid: number; revenue: number; ctr: number | null; cpl: number | null; cpl_target: number | null
  target_share: number | null; booked_conv: number | null; cac: number | null; roas: number | null; mismatch: number; mismatch_red: boolean
  day?: string; branch_id?: number | null; branch?: string; campaign_id?: string | null; campaign?: string; rate?: number | null; note?: string | null
  code?: string | null; first_day?: string | null; status?: 'active' | 'idle' | null
  goal?: string | null; creative?: string | null; budget?: number | null; decision?: string | null
}
export interface TrMe { full: boolean; edit: boolean; settings: boolean }
export interface TrPlanCell { plan: number; fact: number; all: number; percent: number | null; forecast: number | null }
export interface TrReport {
  me: TrMe
  period: [string, string]
  month: string | null
  branches: { id: number; name: string }[]
  campaign_list: { id: string; name: string }[]
  rows: TrRow[]
  total: TrRow
  assigned?: { code: number; auto: number; manual: number; none: number; leads: { id: number; name: string; created_at: string }[] }
  budget?: { budget: number; spent: number; left: number; warn: boolean }
  plan?: { date_from: string; date_to: string; rows: ({ branch_id: number | null; branch: string } & Record<'leads' | 'trial_booked' | 'trial_visited' | 'sales', TrPlanCell>)[] }
  idle?: { id: string; name: string; last_spend: string | null }[]
}
export interface TrSettings {
  me: TrMe
  budget: number
  unqualified: string[]
  rate: { usd: number | null; day: string | null }
  kinds: { code: string; name: string }[]
  branches: { id: number; name: string }[]
  campaigns: { id: string; name: string; branch_id: number | null; branch_set: boolean; branch: string | null; code: string | null; last_spend: string | null; idle: boolean }[]
}
export interface TrFilter { month?: string; date_from?: string; date_to?: string; branch_id?: number | null; campaign_id?: string | null }
type Q = Record<string, string | number | boolean | null | undefined>

export const targetApi = {
  report: (screen: Exclude<TrScreen, 'settings'>, f: TrFilter) => http.get<TrReport>(`/ads/target-report${qs({ screen, ...(f as Q) })}`),
  settings: () => http.get<TrSettings>('/ads/target-report?screen=settings'),
  download: (screen: Exclude<TrScreen, 'settings'>, f: TrFilter) =>
    download(`/ads/target-report${qs({ screen, ...(f as Q), export: true })}`, `target-${screen}.xlsx`),
  saveSettings: (body: { budget: number; unqualified: string[] }) => http.put<TrSettings>('/ads/target-report/settings', body),
  campaign: (id: string, body: Partial<{ branch_id: number | null; code: string | null; goal: string | null; creative: string | null; budget: number | null; decision: string | null }>) =>
    http.put<Record<string, unknown>>(`/ads/target-report/campaigns/${encodeURIComponent(id)}`, body),
  note: (body: { day: string; branch_id: number | null; campaign_id: string | null; text: string }) => http.put<{ text: string | null }>('/ads/target-report/notes', body),
}
