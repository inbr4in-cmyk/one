"""Loading the school's level tests from files (owner, 03.12.2026). The tests and their keys never go through the
code repository: every test is one JSON file put on the server next to its audio, and this job reads the folder.

File: {"level": "Beginner", "kind": "progress" | "final", "title": "Progress Test 1",
       "parts": [{"id": "g1", "section": "Grammar", "title": "...", "minutes": 8, "hint", "text_title", "text",
                  "audio": "beg-pt1-1.mp3", "words": [...], "seconds": 100,
                  "questions": [{"kind": "single", "text", "options": [...], "correct": [0]},
                                {"kind": "input", "text", "accept": ["am", "'m"]},
                                {"kind": "text" | "video", "text", "points": 4}]}]}
Audio files lie in the same folder; they are copied to storage_dir/test-media and played from /api/test-media/."""

import json
import os
import re
import shutil

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Attempt, Level, Question, Test, TestSession

MEDIA_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,60}\.(mp3|m4a)$")
PART_KEYS = ("id", "section", "title", "hint", "minutes", "text_title", "text", "audio", "words", "seconds")


def media_dir() -> str:
    return os.path.join(get_settings().storage_dir, "test-media")


def check(doc: dict, folder: str) -> list[str]:
    """What is wrong with one test file; empty when it can be loaded."""
    bad: list[str] = []
    if not isinstance(doc.get("level"), str) or not doc["level"].strip():
        bad.append("level")
    if doc.get("kind") not in ("progress", "final"):
        bad.append("kind must be progress or final")
    if not isinstance(doc.get("title"), str) or not 1 <= len(doc["title"].strip()) <= 255:
        bad.append("title")
    parts = doc.get("parts")
    if not isinstance(parts, list) or not parts:
        return bad + ["parts"]
    seen = set()
    for i, p in enumerate(parts, 1):
        at = f"part {i}"
        if not isinstance(p, dict):
            bad.append(at)
            continue
        pid = p.get("id")
        if not isinstance(pid, str) or not re.fullmatch(r"[a-z0-9]{1,16}", pid) or pid in seen:
            bad.append(f"{at}: id")
        seen.add(pid)
        if not isinstance(p.get("minutes"), int) or isinstance(p.get("minutes"), bool) or not 1 <= p["minutes"] <= 120:
            bad.append(f"{at}: minutes")
        if p.get("audio") is not None:
            if not isinstance(p["audio"], str) or not MEDIA_NAME.fullmatch(p["audio"]):
                bad.append(f"{at}: audio name")
            elif not os.path.isfile(os.path.join(folder, p["audio"])) and not os.path.isfile(os.path.join(media_dir(), p["audio"])):
                bad.append(f"{at}: audio file {p['audio']} not found")
        if p.get("words") is not None and not (isinstance(p["words"], list) and all(isinstance(w, str) for w in p["words"])):
            bad.append(f"{at}: words")
        qs = p.get("questions")
        if not isinstance(qs, list) or not qs:
            bad.append(f"{at}: questions")
            continue
        for j, q in enumerate(qs, 1):
            qat = f"{at} question {j}"
            if not isinstance(q, dict) or not isinstance(q.get("text"), str) or not 1 <= len(q["text"]) <= 2000:
                bad.append(f"{qat}: text")
                continue
            pts = q.get("points", 1)
            if not isinstance(pts, int) or isinstance(pts, bool) or not 1 <= pts <= 50:
                bad.append(f"{qat}: points")
            kind = q.get("kind")
            if kind == "single":
                opts, right = q.get("options"), q.get("correct")
                if not (isinstance(opts, list) and 2 <= len(opts) <= 8 and all(isinstance(o, str) and o.strip() for o in opts)):
                    bad.append(f"{qat}: options")
                elif not (isinstance(right, list) and len(right) == 1 and isinstance(right[0], int) and 0 <= right[0] < len(opts)):
                    bad.append(f"{qat}: correct")
            elif kind == "input":
                acc = q.get("accept")
                if not (isinstance(acc, list) and acc and all(isinstance(x, str) and x.strip() for x in acc)):
                    bad.append(f"{qat}: accept")
            elif kind not in ("text", "video"):
                bad.append(f"{qat}: kind")
    return bad


async def run(db: AsyncSession, folder: str, commit: bool) -> dict:
    """Reads every *.json of the folder. A test already taken by pupils is never touched; one nobody has taken is
    replaced (the old one goes to the archive). Without `commit` nothing is saved."""
    out: dict = {"applied": commit, "loaded": [], "skipped": [], "errors": []}
    levels = {name.strip().lower(): lid for lid, name in (await db.execute(select(Level.id, Level.name).where(Level.archived_at.is_(None)))).all()}
    media: set[str] = set()
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError) as e:
            out["errors"].append({"file": name, "problems": [f"not readable: {e}"]})
            continue
        bad = check(doc, folder) if isinstance(doc, dict) else ["not an object"]
        level_id = levels.get(doc["level"].strip().lower()) if not bad else None
        if not bad and level_id is None:
            bad = [f"no level named {doc['level']}"]
        if bad:
            out["errors"].append({"file": name, "problems": bad[:30]})
            continue
        from app.services.test_names import name as test_name

        title = test_name((await db.get(Level, level_id)).name, doc["kind"], doc["title"].strip())  # «Beginner Progress Test 1» (owner, 21.12.2026)
        old = await db.scalar(select(Test).where(Test.level_id == level_id, func.lower(Test.title) == title.lower(), Test.archived_at.is_(None)))
        if old is not None:
            used = await db.scalar(select(func.count()).select_from(Attempt).where(Attempt.test_id == old.id, Attempt.trial.is_(False)))
            planned = await db.scalar(select(func.count()).select_from(TestSession).where(TestSession.test_id == old.id))
            if used or planned:
                out["skipped"].append({"file": name, "test": f"{doc['level']}: {title}", "reason": "already used by a group"})
                continue
            from app.services.clock import now
            old.archived_at = now()
        parts = [{k: (f"/api/test-media/{p[k]}" if k == "audio" else p[k]) for k in PART_KEYS if p.get(k) is not None} for p in doc["parts"]]
        points = sum(q.get("points", 1) for p in doc["parts"] for q in p["questions"])
        t = Test(kind=doc["kind"], title=title, level_id=level_id, max_score=points, time_limit_min=sum(p["minutes"] for p in doc["parts"]),
                 is_published=True, scale=[], parts=parts)
        db.add(t)
        await db.flush()
        n = 0
        for p in doc["parts"]:
            if p.get("audio"):
                media.add(p["audio"])
            for q in p["questions"]:
                n += 1
                db.add(Question(test_id=t.id, order=n, part=p["id"], kind=q["kind"], text=q["text"], options=q.get("options", []),
                                correct=q.get("correct", []), accept=q.get("accept"), points=q.get("points", 1)))
        out["loaded"].append({"file": name, "test": f"{doc['level']}: {title}", "kind": doc["kind"], "stages": len(parts), "questions": n,
                              "points": points, "minutes": t.time_limit_min, "replaced": old is not None,
                              "by_hand": sum(1 for p in doc["parts"] for q in p["questions"] if q["kind"] in ("text", "video"))})
    if commit:
        os.makedirs(media_dir(), exist_ok=True)
        for m in sorted(media):
            src = os.path.join(folder, m)
            if os.path.isfile(src):
                shutil.copyfile(src, os.path.join(media_dir(), m))
        await db.commit()
    else:
        await db.rollback()
    return out
