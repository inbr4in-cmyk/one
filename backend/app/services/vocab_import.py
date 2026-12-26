"""Loads the school's word lists from JSON on the server (the words are textbook material and stay out of the repository).

`python -m app.jobs vocab-import-preview <file-or-folder>` shows what would change, `vocab-import-fix` saves it.
Accepted shapes: a list of topics, {"topics": [...]}, or {"levels": [{"level": "Elementary", "topics": [...]}]}.
A topic: {"level", "num", "title", "title_ru", "title_kk", "page", "words": [{"en", "ipa", "ru", "kk", "ex"}]}.
A topic is matched by level + number; loading it again replaces its words."""
import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import VocabTopic

_ALIASES = {"en": ("en", "word", "english"), "ipa": ("ipa", "transcription", "tr"), "ru": ("ru", "russian"), "kk": ("kk", "kz", "kazakh"),
            "ex": ("ex", "example")}


def _word(w: dict) -> dict | None:
    out = {k: next((str(w[a]).strip() for a in names if w.get(a) not in (None, "")), None) for k, names in _ALIASES.items()}
    return out if out["en"] else None


def _topics(data, level: str | None = None) -> list[dict]:
    if isinstance(data, dict) and "levels" in data:
        return [t for lv in data["levels"] for t in _topics(lv.get("topics", []), lv.get("level") or lv.get("name"))]
    if isinstance(data, dict):
        return _topics(data.get("topics", []), data.get("level") or data.get("name") or level)
    out = []
    for i, t in enumerate(data, 1):
        words = [x for x in (_word(w) for w in t.get("words", []) if isinstance(w, dict)) if x]
        out.append({"level": str(t.get("level") or level or "").strip(), "num": int(t.get("num") or t.get("n") or i),
                    "title": str(t.get("title") or t.get("title_en") or t.get("en") or "").strip()[:160],
                    "title_ru": (t.get("title_ru") or t.get("ru") or None), "title_kk": (t.get("title_kk") or t.get("kk") or None),
                    "page": str(t["page"]) if t.get("page") else None, "words": words})
    return out


async def run(db: AsyncSession, path: str, commit: bool) -> None:
    p = Path(path)
    files = sorted(p.glob("*.json")) if p.is_dir() else [p]
    topics = [t for f in files for t in _topics(json.loads(f.read_text(encoding="utf-8")))]
    bad = [t for t in topics if not t["level"] or not t["title"] or not t["words"]]
    if bad:
        print(f"Темы без уровня, названия или слов: {len(bad)}; они пропущены")
    topics = [t for t in topics if t not in bad]
    have = {(t.level, t.num): t for t in await db.scalars(select(VocabTopic))}
    added = changed = same = 0
    for t in topics:
        old = have.get((t["level"], t["num"]))
        if old is None:
            added += 1
            if commit:
                db.add(VocabTopic(**t))
        elif (old.title, old.title_ru, old.title_kk, old.page, old.words) != (t["title"], t["title_ru"], t["title_kk"], t["page"], t["words"]):
            changed += 1
            if commit:
                old.title, old.title_ru, old.title_kk, old.page, old.words = t["title"], t["title_ru"], t["title_kk"], t["page"], t["words"]
        else:
            same += 1
    by_level: dict[str, list[int]] = {}
    for t in topics:
        by_level.setdefault(t["level"], [0, 0])
        by_level[t["level"]][0] += 1
        by_level[t["level"]][1] += len(t["words"])
    for lv, (n, w) in by_level.items():
        print(f"{lv}: тем {n}, слов {w}")
    print(f"Всего тем {len(topics)}, слов {sum(len(t['words']) for t in topics)}. Новых {added}, изменится {changed}, без изменений {same}.")
    if commit:
        await db.commit()
        print("Сохранено.")
    else:
        print("Это предпросмотр, ничего не сохранено.")
