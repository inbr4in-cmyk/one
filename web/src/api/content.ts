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
