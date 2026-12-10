import { http, qs } from './http'

export type ComplaintStatus = 'new' | 'acknowledged' | 'investigating' | 'answered' | 'closed' | 'appealed'

export interface Complaint {
  id: number
  subject: string
  body: string
  status: ComplaintStatus
  created_at: string
  acknowledged_at: string | null
  due_at: string
  answer: string | null
  answered_at: string | null
  branch_id: number | null
  file_url: string | null
  /** Handler view only */
  author_id?: number
  against_user_id?: number | null
  /** Handler list only */
  author_name?: string | null
  against_name?: string | null
  overdue?: boolean
}

export type DocKind = 'rules' | 'recording'

export interface DocumentVersion {
  id: number
  kind: DocKind
  version: string
  title: string
  body: string
  effective_from: string
  upcoming: { version: string; effective_from: string } | null
}

export const complaintsApi = {
  create: (body: { subject: string; body: string; against_user_id?: number | null; file_url?: string | null }) =>
    http.post<Complaint>('/complaints', body, { silent: true }),
  my: () => http.get<Complaint[]>('/complaints/my'),
  list: (status?: ComplaintStatus | '') => http.get<Complaint[]>(`/complaints${qs({ status })}`),
  act: (id: number, action: 'acknowledge' | 'investigate' | 'answer' | 'close' | 'appeal', answer?: string) =>
    http.post<Complaint>(`/complaints/${id}`, { action, answer }, { silent: true }),
}

export interface MyConsent {
  id: number
  document_id: number
  kind: DocKind
  version: string
  student_id: number | null
  accepted_at: string
  revoked_at: string | null
}

export const docsApi = {
  /** 404 when the school has not published this document yet */
  get: (kind: DocKind) => http.get<DocumentVersion>(`/documents/${kind}`, { silent: true }),
  publish: (body: { kind: DocKind; version: string; title: string; body: string; effective_from: string }) =>
    http.post<{ id: number }>('/documents', body, { silent: true }),
  accept: (document_id: number, student_id?: number | null) =>
    http.post<{ accepted_at: string; version: string }>('/consents', { document_id, student_id: student_id ?? null }),
  /** Consents I gave (parents: one per child), newest first */
  my: () => http.get<MyConsent[]>('/consents/my', { silent: true }),
  revoke: (id: number) => http.post<void>(`/consents/${id}/revoke`),
  missing: (branch_id?: number | null) => http.get<{ student_id: number; full_name: string; branch_id: number }[]>(`/consents/status${qs({ branch_id })}`),
}

/** A file for one kind of user (a staff role, parents, students): read and accepted once. */
export interface UserDoc {
  id: number
  audience: string
  title: string
  file_name: string
  url: string | null
  created_at: string
  accepted?: number
}
export interface UserDocAccept {
  id: number
  doc_id: number
  title: string
  audience: string
  audience_name: string
  removed: boolean
  user_id: number
  user_name: string
  accepted_at: string
  ip: string | null
}
export const userDocsApi = {
  list: () => http.get<{ audiences: { code: string; name: string }[]; max: number; docs: UserDoc[] }>('/user-docs'),
  add: (body: { audience: string; title: string; file_key: string; file_name: string }) => http.post<UserDoc>('/user-docs', body, { silent: true }),
  remove: (id: number) => http.delete(`/user-docs/${id}`),
  pending: () => http.get<UserDoc[]>('/user-docs/pending', { silent: true }),
  accept: (doc_ids: number[]) => http.post<void>('/user-docs/accept', { doc_ids }),
  journal: () => http.get<UserDocAccept[]>('/user-docs/journal'),
}

export type ReviewStatus = 'new' | 'in_work' | 'closed'
export interface GisReview {
  id: number
  branch_id: number
  author: string
  body: string
  rating: number
  posted_at: string
  edited_at: string | null
  reply: string | null
  status: ReviewStatus
  note: string | null
}
export interface GisSync {
  added: number
  branches: { id: number; name: string; total: number; added: number; changed: number; error: string | null }[]
}
export const reviewsApi = {
  list: () => http.get<{ items: GisReview[]; ready: boolean; can_load: boolean; can_add: boolean }>('/gis-reviews'),
  add: (body: { branch_id: number; author: string; rating: number; body: string; posted_on: string }) => http.post<GisReview>('/gis-reviews', body, { silent: true }),
  sync: () => http.post<GisSync>('/gis-reviews/sync', {}, { silent: true }),
  act: (id: number, status: ReviewStatus, note: string | null) => http.post<GisReview>(`/gis-reviews/${id}`, { status, note }),
}
