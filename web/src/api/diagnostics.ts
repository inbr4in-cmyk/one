import { http } from './http'

/** «Диагностика» (owner, 18.12.2026): the placement test from a lead or a student card, its result and the difference. */
export type DiagKind = 'kids' | 'adults'
export interface DiagPart { key: string; name: string; value: number }
export interface Diagnostic {
  id: number; kind: DiagKind; kind_name: string; status: 'sent' | 'done'; lead_id: number | null; student_id: number | null
  name: string | null; created_at: string; done_at: string | null; score: number | null; level_name: string | null
  level_code: string | null; token: string | null; parts: DiagPart[]; topics: string[]; pending: boolean
  diff: { from_id: number; from_date: string | null; score: number; from_level: string | null; level_up: number; parts: DiagPart[] } | null
}
export interface DiagLink { id: number; token: string; path: string }
export interface DiagTemplate { kind: DiagKind; name: string; loaded: boolean; levels: { name: string; code: string }[]; updated_at: string | null }

export const diagApi = {
  ofLead: (id: number) => http.get<Diagnostic[]>(`/crm/leads/${id}/diagnostics`, { silent: true }),
  ofStudent: (id: number) => http.get<Diagnostic[]>(`/students/${id}/diagnostics`, { silent: true }),
  sendLead: (id: number, kind: DiagKind) => http.post<DiagLink>(`/crm/leads/${id}/diagnostics`, { kind }),
  sendStudent: (id: number, kind: DiagKind) => http.post<DiagLink>(`/students/${id}/diagnostics`, { kind }),
  cancel: (id: number) => http.post<void>(`/diagnostics/${id}/cancel`),
  report: (id: number) => http.get<{ html: string; can_edit: boolean }>(`/diagnostics/${id}/report`),
  saveRecord: (id: number, record: unknown) => http.put<{ id: number }>(`/diagnostics/${id}/record`, record, { silent: true }),
  templates: () => http.get<DiagTemplate[]>('/diagnostics/templates', { silent: true }),
  upload: (kind: DiagKind, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return http.post<{ kind: DiagKind }>(`/diagnostics/templates/${kind}`, fd)
  },
  open: (token: string) => http.get<{ status: 'sent' | 'done'; html: string | null }>(`/public/diag/${token}`, { silent: true, auth: false }),
  result: (token: string, record: unknown) => http.post<{ ok: boolean }>(`/public/diag/${token}/result`, record, { silent: true, auth: false }),
}
