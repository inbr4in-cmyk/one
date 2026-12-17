import { http, qs } from './http'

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
