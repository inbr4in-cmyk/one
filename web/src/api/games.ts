import { http, qs } from './http'

export type GameCode = 'scramble' | 'pairs' | 'search' | 'daily'
export interface GamesHub { coins: number; earned_today: number; per_day: number; reward: Record<GameCode, number>; daily_done: boolean }
export interface GameItem { ru: string; letters: string[]; done: boolean | null; answer: string | null }
/** A round as the player may see it: the answers come only for words already answered */
export interface GameRound {
  id: number
  game: GameCode
  total: number
  correct: number
  finished: boolean
  ok?: boolean
  items?: GameItem[]
  tries_left?: number | null
  left?: string[]
  right?: string[]
  found?: string[]
  mistakes?: number
  topic?: string
  grid?: string[]
  words?: string[]
}
export interface GameResult { won: boolean; coins: number; correct: number; total: number; seconds: number; earned_today: number; per_day: number; balance: number; answers: string[] }

export const gamesApi = {
  hub: (studentId: number) => http.get<GamesHub>(`/portal/games/${studentId}`),
  start: (studentId: number, game: GameCode) => http.post<GameRound>(`/portal/games/${studentId}/rounds`, { game }),
  check: (id: number, body: { i?: number; answer?: string; en?: string; ru?: string; cells?: number[][] }) =>
    http.post<GameRound>(`/portal/games/rounds/${id}/check`, body),
  finish: (id: number) => http.post<GameResult>(`/portal/games/rounds/${id}/finish`),
}

export interface QuizQuestion { text: string; options: string[]; correct: number; seconds: number }
export interface QuizRow { id: number; title: string; topic: string | null; owner: string; mine: boolean; count: number }
export interface ReadyQuiz { code: string; title: string; topic: string; count: number }
export interface QuizFull { id?: number; code?: string; title: string; topic: string | null; mine?: boolean; questions: QuizQuestion[] }
export type QuizStatus = 'lobby' | 'question' | 'reveal' | 'finished'
export interface QuizShown { text: string; options: string[]; seconds: number; correct: number | null }
export interface HostState {
  id: number
  title: string
  code: string
  status: QuizStatus
  q_index: number
  total: number
  left_ms: number
  players: { id: number; name: string; score: number; right: number }[]
  question?: QuizShown
  answered?: number
  counts?: number[] | null
}
export interface PlayerState {
  id: number
  title: string
  status: QuizStatus
  q_index: number
  total: number
  left_ms: number
  players: number
  score: number
  right: number
  place: number
  question?: QuizShown
  choice?: number | null
  points?: number | null
  top?: { name: string; score: number; me: boolean }[]
}
export interface QuizGameRow { id: number; title: string; status: QuizStatus; created_at: string; players: number }

const quiet = { silent: true } as const
export const quizApi = {
  list: () => http.get<{ items: QuizRow[]; ready: ReadyQuiz[] }>('/quizzes'),
  get: (id: number) => http.get<QuizFull>(`/quizzes/${id}`),
  ready: (code: string) => http.get<QuizFull>(`/quizzes/ready/${code}`),
  create: (body: QuizFull) => http.post<{ id: number }>('/quizzes', body),
  update: (id: number, body: QuizFull) => http.put<{ id: number }>(`/quizzes/${id}`, body),
  remove: (id: number) => http.delete<void>(`/quizzes/${id}`),
  games: () => http.get<QuizGameRow[]>('/quiz-games'),
  startGame: (body: { quiz_id?: number; ready?: string }) => http.post<HostState>('/quiz-games', body),
  host: (id: number) => http.get<HostState>(`/quiz-games/${id}`, quiet),
  next: (id: number) => http.post<HostState>(`/quiz-games/${id}/next`),
  finish: (id: number) => http.post<HostState>(`/quiz-games/${id}/finish`),
  join: (studentId: number, code: string) => http.post<{ game_id: number }>('/portal/quiz/join', { student_id: studentId, code }),
  state: (id: number, studentId: number) => http.get<PlayerState>(`/portal/quiz/games/${id}${qs({ student_id: studentId })}`, quiet),
  answer: (id: number, studentId: number, choice: number) => http.post<{ accepted: boolean }>(`/portal/quiz/games/${id}/answer`, { student_id: studentId, choice }),
}
