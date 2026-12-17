import { download, http } from './http'

/** Certificates after a passed Final Test (owner's ТЗ, 17.12.2026). */
export interface Cert {
  id: number; level_name: string; level_code: string; student_name: string; score: number; max_score: number
  test_date: string; issue_date: string; teacher_name: string; next_level: string | null; issued_at: string
  revoked_at?: string | null; revoke_reason?: string | null; verify_url: string
}
export interface CertCheck {
  valid: boolean; student_name: string; level_name: string; level_code: string; test_date: string; issue_date: string
  branch_name: string; school: string
}
export const certApi = {
  list: (studentId: number) => http.get<{ items: Cert[]; can_manage: boolean }>(`/students/${studentId}/certificates`),
  pdf: (c: Cert) => download(`/certificates/${c.id}/pdf`, `Certificate_${c.id}.pdf`),
  revoke: (id: number, reason: string) => http.post<Cert>(`/certificates/${id}/revoke`, { reason }),
  refreshName: (id: number) => http.post<Cert>(`/certificates/${id}/refresh-name`),
  session: (sessionId: number) => download(`/test-sessions/${sessionId}/certificates.pdf`, `Certificates_${sessionId}.pdf`),
  portal: (studentId: number) => http.get<{ items: Cert[] }>(`/portal/students/${studentId}/certificates`),
  portalPdf: (c: Cert) => download(`/portal/certificates/${c.id}/pdf`, `Certificate_${c.id}.pdf`),
  check: (token: string) => http.get<CertCheck>(`/public/certificates/${token}`, { silent: true, auth: false }),
}
