import { http } from './http'

/** «Материалы»: shared folders with the books' audio, video and PDFs */
export interface LibFolder { id: number; name: string; parent_id: number | null; items: number; mine: boolean }
export interface LibFile {
  id: number
  name: string
  ext: string
  kind: 'audio' | 'video' | 'pdf' | 'image' | 'doc'
  size: number
  url: string
  by: string | null
  created_at: string
  mine: boolean
}
export interface LibPage {
  path: { id: number; name: string }[]
  can_manage: boolean
  piece: number
  max_size: number
  exts: string[]
  folders: LibFolder[]
  files: LibFile[]
}
const qs = (p: Record<string, string | number | null | undefined>) => {
  const s = Object.entries(p).filter(([, v]) => v !== null && v !== undefined && v !== '').map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join('&')
  return s ? `?${s}` : ''
}
export const libraryApi = {
  page: (folder_id: number | null, q = '') => http.get<LibPage>(`/library${qs({ folder_id, q })}`, { silent: true }),
  folder: (parent_id: number | null, name: string) => http.post<{ id: number; name: string }>('/library/folders', { parent_id, name }, { silent: true }),
  renameFolder: (id: number, name: string) => http.patch<{ id: number; name: string }>(`/library/folders/${id}`, { name }),
  removeFolder: (id: number) => http.delete<void>(`/library/folders/${id}`),
  begin: (folder_id: number | null, name: string, size: number) => http.post<{ id: number; piece: number }>('/library/uploads', { folder_id, name, size }, { silent: true }),
  piece: (id: number, offset: number, part: Blob, signal?: AbortSignal) => {
    const f = new FormData()
    f.append('file', part, 'piece')
    return http.put<{ received: number; ready: boolean }>(`/library/uploads/${id}?offset=${offset}`, f, { silent: true, signal })
  },
  renameFile: (id: number, name: string) => http.patch<LibFile>(`/library/files/${id}`, { name }),
  removeFile: (id: number) => http.delete<void>(`/library/files/${id}`),
}
