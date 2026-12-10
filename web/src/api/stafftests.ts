import { http } from './http'

export type StKind = 'single' | 'text'
export type StStatus = 'in_progress' | 'needs_review' | 'done'

export interface StQuestion {
  id?: string
  kind: StKind
  text: string
  options: string[]
  correct: number | null
  points: number
  rubric: string | null
}
export interface StVariant { name: string; questions: StQuestion[] }
export interface StHead {
  id: number
  title: string
  description: string | null
  scale: string | null
  role_codes: string[]
  minutes: number | null
  is_published: boolean
  variants: number
  questions: number
  max_score: number
}
export interface StMine { id: number; status: StStatus; score: number | null; max_score: number; finished_at: string | null; comment: string | null; retake: boolean }
export interface StItem extends StHead { mine: StMine | null; can_start: boolean; taken?: number; to_review?: number }
export interface StFull extends Omit<StHead, 'variants'> { variants: StVariant[]; taken: number }
export interface StBody {
  title: string
  description: string | null
  scale: string | null
  role_codes: string[]
  minutes: number | null
  is_published: boolean
  variants: StVariant[]
}
export interface StPaper {
  id: number
  test_id: number
  title: string
  variant: string
  status: StStatus
  started_at: string
  deadline: string | null
  finished_at: string | null
  answers: Record<string, number | string>
  max_score: number
  score: number | null
  comment: string | null
  scale: string | null
  questions: { id: string; kind: StKind; text: string; options: string[]; points: number }[]
}
export interface StRow {
  id: number
  user_id: number
  full_name: string
  position: string | null
  variant: string
  status: StStatus
  auto_score: number
  score: number | null
  max_score: number
  started_at: string
  finished_at: string | null
  retake: boolean
}
export interface StSheet extends StRow {
  title: string
  scale: string | null
  comment: string | null
  can_review: boolean
  questions: (Required<StQuestion> & { answer: number | string | null; mark: number | null; right: boolean | null })[]
}

export const staffTestsApi = {
  list: () => http.get<{ items: StItem[]; can_edit: boolean; can_results: boolean }>('/training/tests'),
  full: (id: number) => http.get<StFull>(`/training/tests/${id}`, { silent: true }),
  create: (body: StBody) => http.post<{ id: number }>('/training/tests', body, { silent: true }),
  update: (id: number, body: StBody) => http.put<{ id: number }>(`/training/tests/${id}`, body, { silent: true }),
  remove: (id: number) => http.delete<void>(`/training/tests/${id}`),
  start: (id: number) => http.post<StPaper>(`/training/tests/${id}/start`, {}, { silent: true }),
  save: (attemptId: number, answers: Record<string, number | string>) => http.put<{ saved: number }>(`/training/test-attempts/${attemptId}/answers`, { answers }, { silent: true }),
  finish: (attemptId: number, answers: Record<string, number | string>) => http.post<StPaper>(`/training/test-attempts/${attemptId}/finish`, { answers }, { silent: true }),
  results: (id: number) => http.get<{ test: StHead; can_review: boolean; items: StRow[] }>(`/training/tests/${id}/results`, { silent: true }),
  sheet: (attemptId: number) => http.get<StSheet>(`/training/test-attempts/${attemptId}/review`, { silent: true }),
  review: (attemptId: number, body: { marks: Record<string, number>; comment: string | null }) => http.put<{ score: number; status: StStatus }>(`/training/test-attempts/${attemptId}/review`, body, { silent: true }),
  retake: (attemptId: number) => http.post<{ retake: boolean }>(`/training/test-attempts/${attemptId}/retake`, {}),
  removeCourse: (id: number) => http.delete<void>(`/training/courses/${id}`),
}
