import { http } from './http'

/** Word topics of the textbook's vocabulary, attached to homework (owner, 11.12.2026). */
export interface VocabTopic { id: number; level: string; num: number; title: string; title_ru: string | null; title_kk: string | null; count: number }
export interface VocabWord { en: string; ipa: string | null; ru: string | null; kk: string | null; ex?: string | null }
export interface VocabResults {
  topics: VocabTopic[]
  students: { student_id: number; full_name: string; scores: Record<string, { score: number; total: number; at: string } | null> }[]
}
export interface MyTopic extends VocabTopic { done: boolean; started: boolean; score: number | null; total: number | null }
export interface VocabReview { en: string; ru: string | null; kk: string | null; ok: boolean }
export interface MyWords extends MyTopic { words: VocabWord[]; questions: number; review: VocabReview[] | null }
export type VocabQuestion =
  | { kind: 'en2tr'; en: string; ipa: string | null; options: { ru: string | null; kk: string | null }[] }
  | { kind: 'tr2en'; ru: string | null; kk: string | null; options: { en: string }[] }
  | { kind: 'audio'; say: string; options: { en: string }[] }

export const vocabApi = {
  topics: () => http.get<VocabTopic[]>('/vocab/topics', { silent: true }),
  attach: (homeworkId: number, topicIds: number[]) => http.put<VocabTopic[]>(`/homework/${homeworkId}/vocab`, { topic_ids: topicIds }, { silent: true }),
  results: (homeworkId: number) => http.get<VocabResults>(`/homework/${homeworkId}/vocab-results`, { silent: true }),
  mine: (studentId: number, homeworkId: number, topicId: number) => http.get<MyWords>(`/portal/students/${studentId}/homework/${homeworkId}/vocab/${topicId}`),
  start: (studentId: number, homeworkId: number, topicId: number) =>
    http.post<{ questions: VocabQuestion[] }>(`/portal/homework/${homeworkId}/vocab/${topicId}/start`, { student_id: studentId }),
  finish: (studentId: number, homeworkId: number, topicId: number, answers: (number | null)[]) =>
    http.post<{ score: number; total: number; coins: boolean; review: VocabReview[] }>(`/portal/homework/${homeworkId}/vocab/${topicId}/finish`, { student_id: studentId, answers }),
}

/** The device's own voice: the same on the site and in the app. */
export function sayWord(text: string, slow = false) {
  try {
    const u = new SpeechSynthesisUtterance(text.replace(/\(.*?\)/g, ' '))
    u.lang = 'en-GB'
    u.rate = slow ? 0.55 : 0.9
    window.speechSynthesis.cancel()
    window.speechSynthesis.speak(u)
  } catch {
    /* no voice on this device */
  }
}
