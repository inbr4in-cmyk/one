import { download, http, qs } from './http'

/** SMM content plan (owner, 15.12.2026): a week loaded from Excel, the fact marked in the programme. */
export type ContentStatus = 'planned' | 'ready' | 'published' | 'missed'
export interface ContentItem {
  id: number; day: string; time: string | null; account: string | null; format: string; qty: number; code: string; topic: string
  coauthor: string | null; rubric: string | null; lang: string | null; code_word: string | null; script: string | null
  responsible: string | null; status: ContentStatus; done_qty: number | null; link: string | null; note: string | null
  marked_by: string | null; marked_at: string | null; todo: boolean; late: boolean
}
export interface ContentSummary { format: string; plan: number; done: number; days: Record<string, { plan: number; done: number }> }
export interface ContentWeek { week_start: string; week_end: string; items: ContentItem[]; summary: ContentSummary[]; weeks: string[]; can_edit: boolean }
export interface ContentImport { rows: number; weeks: string[]; replaced: number; errors: string[]; saved: boolean }

export const contentApi = {
  week: (week?: string) => http.get<ContentWeek>(`/content-plan${qs({ week })}`),
  importFile: (file: File, commit: boolean) => {
    const fd = new FormData()
    fd.append('file', file)
    return http.post<ContentImport>(`/content-plan/import${qs({ commit: commit || undefined })}`, fd, { silent: true })
  },
  mark: (id: number, body: { status: ContentStatus; done_qty?: number | null; link?: string | null; note?: string | null }) =>
    http.patch<ContentItem>(`/content-plan/items/${id}`, body, { silent: true }),
  template: () => download('/content-plan/template', 'content-plan-template.xlsx'),
}

/** ТЗ SMM v5 п. 6.3, 15 (owner 19.12.2026): weekly statistics by platform and competitors' notes. */
export const SMM_FIELDS = ['followers', 'posts', 'reach', 'views', 'likes', 'comments', 'saves', 'shares'] as const
export type SmmField = (typeof SMM_FIELDS)[number]
export type SmmRow = { platform: string; auto: SmmField[]; check: string | null } & Record<SmmField, number | null>
export interface SmmStats {
  week_start: string; week_end: string; first: string; rows: SmmRow[]
  history: ({ week: string; platform: string } & Record<SmmField, number | null>)[]
  top: { permalink: string | null; kind: string; caption: string | null; likes: number | null; comments: number | null; posted_at: string }[]
  avg: { kind: 'rubric' | 'lang'; name: string; posts: number; likes: number }[]
  crm: { source: string; name: string; leads: number; trials: number; paid: number }[]
  can_edit: boolean
}
export interface Competitor {
  id: number; report_date: string; competitor: string; news: string; takeaway: string | null; source: string | null
  trend: string | null; unconfirmed: boolean; created_by: string | null
}
export type CompetitorIn = Omit<Competitor, 'id' | 'created_by'>
export interface Competitors { rows: Competitor[]; names: string[]; dates: string[]; can_edit: boolean }

export const smmApi = {
  stats: (week?: string) => http.get<SmmStats>(`/smm/stats${qs({ week })}`),
  saveStat: (body: { week_start: string; platform: string; check: string | null } & Partial<Record<SmmField, number | null>>) =>
    http.put<SmmRow>('/smm/stats', body, { silent: true }),
  competitors: (p: { competitor?: string; date_from?: string; date_to?: string }) => http.get<Competitors>(`/smm/competitors${qs(p)}`),
  addCompetitor: (b: CompetitorIn) => http.post<Competitor>('/smm/competitors', b, { silent: true }),
  editCompetitor: (id: number, b: CompetitorIn) => http.put<Competitor>(`/smm/competitors/${id}`, b, { silent: true }),
  removeCompetitor: (id: number) => http.delete(`/smm/competitors/${id}`),
}
