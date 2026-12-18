import { download, http, qs } from './http'

/** Договоры учеников (owner 17.12.2026): every student gets one automatically; the PDF comes from the owner's template. */
export type ContractStatus = 'waiting' | 'ready' | 'signed' | 'terminated'
export interface Contract {
  id: number; student_id: number; student: string | null; branch_id: number; number: string; contract_date: string | null
  date_source: string | null; status: ContractStatus; missing: { key: string; text: string }[]
  book_kind: 'paid' | 'free' | 'none' | null; photo_ok: boolean | null; has_scan: boolean; signed_at: string | null
  terminated_on: string | null; terminate_reason: string | null
  customer: { name: string | null; phone: string | null; relation: string | null; document: string | null; address: string | null; self: boolean; by_age?: boolean; iin_tail: string | null; has_iin: boolean } | null
}
export interface ContractCard {
  contract: Contract | null; reason?: string; can_edit?: boolean; can_manage?: boolean
  preview?: Record<string, string | null>
}
export interface CustomerIn {
  self_customer?: boolean; name?: string | null; phone?: string | null; relation?: string | null; iin?: string | null
  document?: string | null; address?: string | null; book_kind?: string | null; photo_ok?: boolean | null; contract_date?: string | null
}
export interface ContractTemplate { version: number; file: string; name: string; uploaded_at: string }

export const contractsApi = {
  ofStudent: (studentId: number) => http.get<ContractCard>(`/students/${studentId}/contract`),
  save: (studentId: number, body: CustomerIn) => http.put<ContractCard>(`/students/${studentId}/contract`, body, { silent: true }),
  pdf: (id: number) => download(`/contracts/${id}/pdf`, `dogovor-${id}.pdf`),
  scan: (id: number) => download(`/contracts/${id}/scan`, `dogovor-${id}`),
  upload: (id: number, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return http.post<Contract>(`/contracts/${id}/scan`, fd, { silent: true })
  },
  terminate: (id: number, on: string, reason: string) => http.post<Contract>(`/contracts/${id}/terminate`, { on, reason }),
  journal: (p: { q?: string; branch_id?: number | null; status?: string }) =>
    http.get<{ items: Contract[]; counts: Record<string, number>; template: ContractTemplate | null; can_manage: boolean }>(`/contracts${qs(p)}`),
  template: (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return http.post<ContractTemplate>('/contracts/template', fd, { silent: true })
  },
}
