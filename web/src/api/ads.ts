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
  budget?: { budget_usd: number; spent_usd: number; left_usd: number; budget: number | null; spent: number; left: number | null; warn: boolean; rate: number | null }
  plan?: { date_from: string; date_to: string; rows: ({ branch_id: number | null; branch: string } & Record<'leads' | 'trial_booked' | 'trial_visited' | 'sales', TrPlanCell>)[] }
  idle?: { id: string; name: string; last_spend: string | null }[]
}
export interface TrSettings {
  me: TrMe
  budget: number
  budget_usd: number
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
  saveSettings: (body: { budget_usd: number; unqualified: string[] }) => http.put<TrSettings>('/ads/target-report/settings', body),
  campaign: (id: string, body: Partial<{ branch_id: number | null; code: string | null; goal: string | null; creative: string | null; budget: number | null; decision: string | null }>) =>
    http.put<Record<string, unknown>>(`/ads/target-report/campaigns/${encodeURIComponent(id)}`, body),
  note: (body: { day: string; branch_id: number | null; campaign_id: string | null; text: string }) => http.put<{ text: string | null }>('/ads/target-report/notes', body),
}

/** «Креативы» (owner's ТЗ 26.12.2026): library, approval, ads ↔ creatives, results, signals, settings. */
export type CrStatus = 'draft' | 'review' | 'approved' | 'rejected'
export type CrDecision = 'extend' | 'off' | 'banner' | 'few'
export interface Creative {
  id: number; week: string; num: number; code: string; old_code: string | null; branch_id: number | null; audience: string
  hook: string | null; text_ru: string | null; text_kk: string | null; banner_url: string | null; story_url: string | null
  banner: string | null; story: string | null; status: CrStatus; comment: string | null; via_ai: boolean
  created_by: string | null; created_at: string; decided_by: string | null; decided_at: string | null; running: boolean; ads: string[]
  unsure: boolean; has_banner: boolean
}
export type CreativeIn = Partial<Pick<Creative, 'branch_id' | 'audience' | 'hook' | 'text_ru' | 'text_kk' | 'banner_url' | 'story_url' | 'old_code'>> & { week?: string; num?: number | null; status?: 'draft' | 'review' }
export interface CrSignal { key: string; kind: string; text: string; creative_id?: number | null; code?: string | null; director?: boolean }
export interface CrAd { ad_id: string; name: string; adset: string; campaign_id: string; campaign: string; last_spend: string | null; spend30: number; creative_id: number | null; how: string | null; running: boolean; code: string | null }
export interface CrRow {
  creative_id: number | null; code: string; week?: string | null; audience?: string; branch_id: number | null; branch: string; kind?: 'noad' | 'none'
  spend_usd: number; spend: number; results: number; leads: number; targeted: number; booked: number; visited: number; paid: number; revenue: number
  cpl: number | null; cac: number | null; freq?: number | null; all_leads?: number; all_paid?: number; all_cac?: number | null
  hint?: CrDecision | null; decision?: CrDecision | null; note?: string | null
}
export interface CrSettings {
  audiences: string[]; aud_shares: Record<string, number>; branch_shares: Record<string, number>; cpl_k: number; freq_max: number
  per_week: number; few: number; folder: string; budget_usd: number; budget_kzt: number | null; rate: { usd: number | null; day: string | null }
  branches: { id: number; name: string }[]; can_edit: boolean
}
export const creativesApi = {
  list: (f: { week?: string; status?: string; audience?: string; branch_id?: number | null }) =>
    http.get<{ items: Creative[]; me: { edit: boolean; decide: boolean }; audiences: string[]; signals: CrSignal[] }>(`/ads/creatives${qs(f as Q)}`),
  download: () => download('/ads/creatives?export=true', 'creatives.xlsx'),
  create: (b: CreativeIn) => http.post<Creative>('/ads/creatives', b),
  patch: (id: number, b: CreativeIn) => http.patch<Creative>(`/ads/creatives/${id}`, b),
  upload: (id: number, kind: 'banner' | 'story', file: File) => {
    const fd = new FormData()
    fd.append('kind', kind)
    fd.append('file', file)
    return http.post<Creative>(`/ads/creatives/${id}/file`, fd)
  },
  decide: (id: number, approve: boolean, comment: string | null) => http.post<Creative>(`/ads/creatives/${id}/decide`, { approve, comment }),
  ads: () => http.get<{ items: CrAd[] }>('/ads/creatives/ads'),
  link: (adId: string, creativeId: number | null) => http.put<{ ad_id: string; creative_id: number | null }>(`/ads/creatives/ads/${encodeURIComponent(adId)}`, { creative_id: creativeId }),
  pick: () => http.get<{ id: number; code: string; audience: string; status: CrStatus }[]>('/ads/creatives/pick', { silent: true }),
  results: (f: { date_from?: string; date_to?: string; month?: string; branch_id?: number | null }) =>
    http.get<{ period: [string, string]; rows: CrRow[]; extra: CrRow[]; total: CrRow; avg_cpl: number | null; school_cac: number | null; me: { edit: boolean } }>(`/ads/creatives/results${qs(f as Q)}`),
  resultsXlsx: (f: { date_from?: string; date_to?: string }) => download(`/ads/creatives/results${qs({ ...(f as Q), export: true })}`, 'creatives-results.xlsx'),
  decision: (id: number, week: string, decision: CrDecision | null, note: string | null) => http.put(`/ads/creatives/${id}/decision`, { week, decision, note }),
  settings: () => http.get<CrSettings>('/ads/creatives/settings'),
  saveSettings: (b: Pick<CrSettings, 'audiences' | 'aud_shares' | 'branch_shares' | 'cpl_k' | 'freq_max' | 'per_week' | 'few' | 'folder'>) => http.put<CrSettings>('/ads/creatives/settings', b),
}
