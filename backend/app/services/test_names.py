"""Final and Progress tests are named by the level (owner, 21.12.2026): «Beginner Final Test», «Beginner Progress Test 1».
The tests on prod were renamed so on 21.12; `python -m app.jobs tests-rename-preview|fix` does the same for others."""
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Level, Test


def name(level: str, kind: str, title: str = "", number: int | None = None) -> str:
    """«Progress Test 2» on Beginner → «Beginner Progress Test 2»; a final → «Beginner Final Test». Other kinds keep the title."""
    if kind == "final":
        return f"{level} Final Test"
    if kind != "progress":
        return title
    if number is None:
        m = re.search(r"(\d+)", title or "")
        number = int(m.group(1)) if m else 1
    return f"{level} Progress Test {number}"


async def rename(db: AsyncSession, commit: bool) -> dict:
    levels = {lv.id: lv.name for lv in await db.scalars(select(Level))}
    changed = 0
    for t in await db.scalars(select(Test).where(Test.kind.in_(("progress", "final")), Test.level_id.is_not(None),
                                                 Test.archived_at.is_(None)).order_by(Test.level_id, Test.id)):
        new = name(levels.get(t.level_id, ""), t.kind, t.title)
        if not levels.get(t.level_id) or new == t.title:
            continue
        print(f"тест {t.id}: «{t.title}» → «{new}»")
        changed += 1
        if commit:
            t.title = new
    if commit:
        await db.commit()
    print(f"Итого: {changed}" + ("" if commit else " (проверка, ничего не изменено)"))
    return {"changed": changed}
