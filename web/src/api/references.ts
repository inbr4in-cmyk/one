import { download, http, qs } from './http'

/** «Справка об обучении» (owner's ТЗ, 17.12.2026). */
export type RefStatus = 'review' | 'sign' | 'ready' | 'void'
export interface StudyRef {
  id: number; number: string | null; status: RefStatus; purpose: string; student_id: number; student: string | null; branch_id: number
  issued_at: string | null; created_at: string; created_kind: 'staff' | 'student' | 'parent'; created_by: string | null
  ready_at: string | null; has_scan: boolean; void_reason: string | null; review_note: string | null
}
export interface RefData {
  ip_name: string; director: string; branch: string; address: string; phone: string; full_name: string; gender: string | null
  birth: string | null; start: string | null; level: string; groups: string; schedule: string; form: string; purpose: string
}
export type RefMissing = 'birth_date' | 'gender' | 'study_start' | 'level'
export interface RefCheck {
  data: RefData; blocks: string[]; missing: RefMissing[]; warnings: string[]
  groups: { id: number; name: string; level: string | null; picked: boolean }[]
  study_start_hint: string | null; open: StudyRef | null
  card: { birth_date: string | null; gender: string | null; study_start: string | null; source: string | null }
}
export interface RefIssue {
  purpose: string; with_birth: boolean; with_schedule: boolean; group_ids?: number[] | null; level_id?: number | null
  birth_date?: string | null; gender?: 'm' | 'f' | null; study_start?: string | null
}
export interface PortalRef { id: number; number: string | null; status: RefStatus; purpose: string; created_at: string; ready: boolean }
export interface PortalRefPage {
  preview: { full_name: string; branch: string; level: string; groups: string; schedule: string; start: string | null }
  can_request: boolean; blocked: string[]; items: PortalRef[]
}

export const refsApi = {
  check: (studentId: number, p: { group_ids?: string; level_id?: number | null; with_birth: boolean; with_schedule: boolean; purpose: string }) =>
    http.get<RefCheck>(`/students/${studentId}/reference/check${qs(p)}`),
  issue: (studentId: number, body: RefIssue) => http.post<StudyRef>(`/students/${studentId}/references`, body, { silent: true }),
  ofStudent: (studentId: number) => http.get<{ items: StudyRef[]; can_void: boolean }>(`/students/${studentId}/references`),
  journal: (p: { q?: string; branch_id?: number | null; date_from?: string; date_to?: string; status?: string }) =>
    http.get<{ items: StudyRef[]; legal: { ip_name: string; director: string }; can_void: boolean; can_legal: boolean }>(`/references${qs(p)}`),
  legal: (ip_name: string, director: string) => http.put<{ ip_name: string; director: string }>('/references/legal', { ip_name, director }),
  pdf: (id: number) => download(`/references/${id}/pdf`, `spravka-${id}.pdf`),
  scan: (id: number) => download(`/references/${id}/scan`, `spravka-${id}`),
  upload: (id: number, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return http.post<StudyRef>(`/references/${id}/scan`, fd, { silent: true })
  },
  void: (id: number, reason: string) => http.post<StudyRef>(`/references/${id}/void`, { reason }),
  portal: (studentId: number) => http.get<PortalRefPage>(`/portal/students/${studentId}/reference`),
  ask: (studentId: number, purpose: string) => http.post<PortalRef>(`/portal/students/${studentId}/references`, { purpose }, { silent: true }),
  portalScan: (id: number) => download(`/portal/references/${id}/scan`, `spravka-${id}`),
  report: (id: number, text: string) => http.post<{ ok: boolean }>(`/portal/references/${id}/report`, { text }),
}
