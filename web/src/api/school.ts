import { http, qs } from './http'

/** «О нас»: Word files read by the server into blocks */
export interface DocRun { text: string; b?: boolean; i?: boolean; href?: string }
export type DocBlock =
  | { t: 'h'; level: number; text: string }
  | { t: 'p'; runs: DocRun[] }
  | { t: 'list'; ordered: boolean; items: DocRun[][] }
  | { t: 'table'; rows: DocRun[][][] }
export interface AboutDoc { id: number; title: string; file_name: string; position: number; updated_at: string; blocks: DocBlock[] }

export interface NewsItem {
  id: number
  kind: 'news' | 'announcement'
  title: string
  body: string
  audience: 'all' | 'staff' | 'clients'
  branch_id: number | null
  branch: string | null
  published_at: string
  author: string | null
  can_edit: boolean
  files: NewsFile[]
}
export interface NewsFile { key: string; name: string; size: number; kind: 'image' | 'file'; url: string }
export interface NewsBody {
  kind: 'news' | 'announcement'
  title: string
  body: string
  audience: 'all' | 'staff' | 'clients'
  branch_id: number | null
  files: { key: string; name: string }[]
}

/** The student's way through the courses */
export interface MapLevel {
  id: number
  name: string
  color: string
  months: number
  lessons: number
  lessons_done: number
  state: 'done' | 'current' | 'next'
  /** the day a passed course was finished: the last lesson of it, or the Final Test */
  ended_on?: string | null
  finish_on: string | null
  group?: string | null
  /** the student's own certificate of this level (owner, 18.12.2026) */
  certificate?: MapCert | null
}
export interface MapCert { id: number; test_date: string | null; issue_date: string | null; level_code: string | null; score: number | null; max_score: number | null; verify_url: string; qr: string }
export interface LearningMapData { levels: MapLevel[]; current_level_id: number | null; finish_on: string | null; per_week: number; percent: number }

const form = (file: File) => {
  const fd = new FormData()
  fd.append('file', file)
  return fd
}
export const schoolApi = {
  about: () => http.get<{ docs: AboutDoc[]; can_edit: boolean; socials?: { kind: string; url: string }[] }>('/about', { silent: true }),
  aboutAdd: (file: File) => http.post<AboutDoc>('/about', form(file), { silent: true }),
  aboutReplace: (id: number, file: File) => http.put<AboutDoc>(`/about/${id}/file`, form(file), { silent: true }),
  aboutRename: (id: number, title: string) => http.patch<AboutDoc>(`/about/${id}`, { title }),
  aboutRemove: (id: number) => http.delete<void>(`/about/${id}`),
  news: (p: { kind?: string | null; before_id?: number | null } = {}) => http.get<{ items: NewsItem[]; can_create: boolean }>(`/news${qs(p)}`, { silent: true }),
  newsAdd: (body: NewsBody) => http.post<NewsItem & { notified: number }>('/news', body, { silent: true }),
  newsEdit: (id: number, body: { title: string; body: string; kind: 'news' | 'announcement'; files: { key: string; name: string }[] }) => http.patch<NewsItem>(`/news/${id}`, body, { silent: true }),
  newsRemove: (id: number) => http.delete<void>(`/news/${id}`),
  map: (studentId: number) => http.get<LearningMapData>(`/students/${studentId}/map`, { silent: true }),
  myMap: (studentId: number) => http.get<LearningMapData>(`/portal/students/${studentId}/map`, { silent: true }),
}
