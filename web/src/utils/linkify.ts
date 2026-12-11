/** Splits plain text into pieces; web addresses become links (http/https only). The text itself is never treated as HTML. */
export interface TextPiece { text: string; href?: string }

const RE = /(https?:\/\/|www\.|t\.me\/|wa\.me\/|instagram\.com\/)[^\s<>"'«»]+/gi
const TAIL = /[.,;:!?)\]}]+$/

export function linkify(src: string | null | undefined): TextPiece[] {
  const s = src ?? ''
  const out: TextPiece[] = []
  let last = 0
  for (const m of s.matchAll(RE)) {
    const at = m.index ?? 0
    // "www." or "t.me/" in the middle of a word or an e-mail is not a link
    if (at > 0 && /[\w@.\-/]/.test(s.charAt(at - 1))) continue
    const raw = m[0].replace(TAIL, '')
    const href = /^https?:\/\//i.test(raw) ? raw : `https://${raw}`
    let ok = false
    try { const u = new URL(href); ok = (u.protocol === 'http:' || u.protocol === 'https:') && u.hostname.includes('.') } catch { ok = false }
    if (!ok) continue
    if (at > last) out.push({ text: s.slice(last, at) })
    out.push({ text: raw, href })
    last = at + raw.length
  }
  if (last < s.length) out.push({ text: s.slice(last) })
  return out
}
