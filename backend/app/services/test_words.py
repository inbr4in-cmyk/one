"""Owner 18.12.2026: the essay in Writing — Intermediate 100–150 words, Upper-Intermediate 150–200, Advanced 200–250.
Job test-words-preview|fix: rewrites the word count in the Writing questions of the level tests (or adds it)."""
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Level, Question, Test

WORDS = {"intermediate": (100, 150), "upper-intermediate": (150, 200), "advanced": (200, 250), "advance": (200, 250)}
COUNT = re.compile(r"(\d{2,3})\s*[–—-]\s*(\d{2,3})(\s*words)", re.I)


def _key(name: str) -> str:
    return re.sub(r"\s+", "-", (name or "").strip().lower())


def fixed(text: str, lo: int, hi: int) -> str:
    if COUNT.search(text):
        return COUNT.sub(lambda m: f"{lo}–{hi}{m.group(3)}", text, count=1)
    return f"{text.rstrip()} ({lo}–{hi} words)"


async def run(db: AsyncSession, commit: bool) -> None:
    changed = []
    for t, lv in (await db.execute(select(Test, Level).join(Level, Level.id == Test.level_id).where(
            Test.kind.in_(("progress", "final")), Test.archived_at.is_(None)))).all():
        rng = WORDS.get(_key(lv.name))
        if not rng or not t.parts:
            continue
        writing = {p["id"] for p in t.parts if "writing" in f"{p.get('section') or ''} {p.get('title') or ''}".lower()}
        for q in await db.scalars(select(Question).where(Question.test_id == t.id, Question.archived_at.is_(None),
                                                        Question.kind == "text", Question.part.in_(writing or {"-"}))):
            new = fixed(q.text, *rng)[:2000]
            if new != q.text:
                m = COUNT.search(q.text)
                changed.append((t, lv, q, m.group(0) if m else "(нет)"))
                q.text = new
    for t, lv, q, old in changed:
        print(f"test {t.id} {lv.name} {t.title}: question {q.id}: {old} -> {WORDS[_key(lv.name)][0]}–{WORDS[_key(lv.name)][1]} words")
    print(f"{len(changed)} questions", "SAVED" if commit else "(preview, nothing saved)")
    await (db.commit() if commit else db.rollback())
