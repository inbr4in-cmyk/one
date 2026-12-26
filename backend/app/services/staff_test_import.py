"""Loading tests for the staff from files (owner, 10.12.2026). The tests hold the answer key, so they never go
through the code repository: every test is a JSON file put on the server, and this job reads the folder.

    python -m app.jobs training-tests-import-preview /root/staff-tests
    python -m app.jobs training-tests-import-fix /root/staff-tests

File: {"title": "...", "variant": "А" (optional), "description", "minutes", "grading": text | [..] | {..},
       "suggested_roles": ["sales", "Офис-менеджер"], "published": true,
       "questions": [{"text", "options": [..], "correct": index from 0, "points": 2}],
       "open_tasks": [{"title", "text", "points": 10, "rubric": [{"criterion", "points"}] | text}]}
Files with the same title are the variants of one test (the name of a variant: the field «variant», else the letter
at the end of the file name: manager-test-A.json). A test with that title already in the base is left as it is."""

import json
import os
import re

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Role, StaffTest


def _text(v) -> str | None:
    """A scale or a rubric written as text, a list or a table: one readable text."""
    if v is None:
        return None
    if isinstance(v, str):
        return v.strip() or None
    if isinstance(v, dict):
        return "\n".join(f"{k}: {_text(x) or ''}" for k, x in v.items()) or None
    if isinstance(v, list):
        rows = []
        for x in v:
            if isinstance(x, dict):
                name = x.get("criterion") or x.get("range") or x.get("title") or x.get("text") or ""
                val = x.get("points", x.get("label", x.get("meaning", "")))
                rows.append(f"{name}: {val}".strip(": ") if name or val else json.dumps(x, ensure_ascii=False))
            else:
                rows.append(str(x))
        return "\n".join(rows) or None
    return str(v)


def variant(doc: dict, name: str) -> tuple[dict | None, list[str]]:
    bad: list[str] = []
    qs = []
    for i, q in enumerate(doc.get("questions") or [], 1):
        opts = q.get("options") if isinstance(q, dict) else None
        ok = (isinstance(q, dict) and isinstance(q.get("text"), str) and q["text"].strip() and isinstance(opts, list)
              and 2 <= len(opts) <= 8 and all(isinstance(o, str) and o.strip() for o in opts)
              and isinstance(q.get("correct"), int) and not isinstance(q.get("correct"), bool) and 0 <= q["correct"] < len(opts))
        if not ok:
            bad.append(f"question {i}")
            continue
        qs.append({"kind": "single", "text": q["text"], "options": opts, "correct": q["correct"], "points": int(q.get("points") or 1)})
    for i, q in enumerate(doc.get("open_tasks") or [], 1):
        if not isinstance(q, dict) or not isinstance(q.get("text"), str) or not q["text"].strip():
            bad.append(f"open task {i}")
            continue
        head = (q.get("title") or "").strip()
        qs.append({"kind": "text", "text": f"{head}\n{q['text']}" if head else q["text"], "options": [], "correct": None,
                   "points": int(q.get("points") or 10), "rubric": _text(q.get("rubric"))})
    if not qs:
        bad.append("no questions")
    return (None, bad) if bad else ({"name": name, "questions": qs}, [])


async def run(db: AsyncSession, folder: str, commit: bool) -> dict:
    from app.modules.work.staff_tests import clean, top

    out: dict = {"loaded": [], "skipped": [], "errors": {}}
    groups: dict[str, list[tuple[str, dict]]] = {}
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8-sig") as f:
                doc = json.load(f)
        except (OSError, ValueError) as e:
            out["errors"][name] = [f"not a JSON file: {e}"]
            continue
        if not isinstance(doc, dict) or not isinstance(doc.get("title"), str) or not 3 <= len(doc["title"].strip()) <= 255:
            out["errors"][name] = ["title"]
            continue
        groups.setdefault(doc["title"].strip(), []).append((name, doc))
    roles = {r.code: r for r in await db.scalars(select(Role).where(Role.archived_at.is_(None)))}
    by_name = {r.name.strip().lower(): r.code for r in roles.values()}
    for title, files in groups.items():
        if await db.scalar(select(StaffTest.id).where(func.lower(StaffTest.title) == title.lower(), StaffTest.archived_at.is_(None))):
            out["skipped"].append(f"{title}: already in the base")
            continue
        variants, bad = [], False
        for name, doc in files:
            m = re.search(r"[-_ ]([A-Za-zА-Яа-я])\.json$", name)
            vname = str(doc.get("variant") or (m.group(1).upper() if m and len(files) > 1 else "")).strip()
            v, errs = variant(doc, vname)
            if errs:
                out["errors"][name], bad = errs, True
            else:
                variants.append(v)
        if bad:
            continue
        first = files[0][1]
        codes, unknown = [], []
        for r in first.get("suggested_roles") or first.get("roles") or []:
            code = r if r in roles else by_name.get(str(r).strip().lower())
            (codes if code else unknown).append(code or r)
        variants = clean(variants)
        line = {"title": title, "variants": [v["name"] or "—" for v in variants], "questions": [len(v["questions"]) for v in variants],
                "max_score": [top(v) for v in variants], "roles": codes, "unknown_roles": unknown, "minutes": first.get("minutes")}
        out["loaded"].append(line)
        if commit:
            db.add(StaffTest(title=title, description=_text(first.get("description")), scale=_text(first.get("grading")),
                             role_codes=codes, minutes=first.get("minutes") if isinstance(first.get("minutes"), int) else None,
                             is_published=bool(first.get("published", True)), variants=variants))
    if commit:
        await db.commit()
    out["committed"] = commit
    return out
