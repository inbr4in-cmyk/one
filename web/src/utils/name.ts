/** Names are kept as «Фамилия Имя Отчество»: a person is greeted by the second word (owner, 11.12.2026). */
export function firstName(full: string | null | undefined): string {
  const p = (full ?? '').trim().split(/\s+/).filter(Boolean)
  return (p.length >= 2 ? p[1] : p[0]) ?? ''
}
