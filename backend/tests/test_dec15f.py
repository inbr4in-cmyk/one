"""Owner 15.12.2026: SMM content plan loaded from Excel each week; the fact is marked in the programme."""
import io
from datetime import UTC, date, datetime, time, timedelta

import openpyxl

from app.modules.content_plan import HEAD
from app.services.clock import today
from tests.conftest import login, make_staff


def _xlsx(rows, head=HEAD) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "План"
    ws.append(head)
    for r in rows:
        ws.append(r)
    ws2 = wb.create_sheet("Сводка")
    ws2.append(["Формат", "=SUM(1,2)"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


MON = today() - timedelta(days=today().weekday())


def _week(d0=MON):
    return [
        [datetime.combine(d0, time()), "весь день", "@1eng.kz", "Сторис", 5, "С-1", "Слово недели", None, "Сторис дня", "RU", None, "09:00 — опрос", "SMM"],
        [d0.strftime("%d.%m.%Y"), time(17, 40), "@1eng.kz", "Reels", 1, "H1", "Тренд [уточнить песню]", "@1eng.ielts", "Тренд", "RU", "ПРОБНЫЙ", "Хук…", "SMM"],
        [d0 + timedelta(days=2), "10:00", None, "Съёмка", 6, "I-съёмка", "Съёмка 6 роликов", None, None, None, None, None, "Видеограф"],
    ]


async def test_smm_loads_the_week_and_marks_the_fact(client, db, owner_h, monkeypatch):
    from app.modules import content_plan
    monkeypatch.setattr(content_plan, "now", lambda: datetime.now(UTC) + timedelta(days=7))  # past every planned time
    smm = await make_staff(db, "smm", ["Янги шахар"], "+77020001501", "SMM Акмарал")
    sales = await make_staff(db, "sales", ["Янги шахар"], "+77020001502", "Продажи")
    h = await login(client, smm.phone)
    url = "/api/content-plan/import"
    f = {"file": ("plan.xlsx", _xlsx(_week()), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    r = await client.post(url, headers=h, files=f)
    assert r.status_code == 200 and r.json() == {"rows": 3, "weeks": [MON.isoformat()], "replaced": 0, "errors": [], "saved": False}
    assert (await client.post(url + "?commit=true", headers=await login(client, sales.phone), files=f)).status_code == 403
    assert (await client.post(url + "?commit=true", headers=h, files=f)).json()["saved"] is True

    wk = (await client.get(f"/api/content-plan?week={MON.isoformat()}", headers=owner_h)).json()
    items = wk["items"]
    assert [i["code"] for i in items] == ["С-1", "H1", "I-съёмка"] and items[1]["time"] == "17:40" and items[1]["todo"] is True
    assert wk["can_edit"] is True and wk["weeks"] == [MON.isoformat()]
    sm = {s["format"]: (s["plan"], s["done"]) for s in wk["summary"]}
    assert sm == {"Сторис": (5, 0), "Reels": (1, 0), "Съёмка": (6, 0)}

    st = items[0]["id"]
    r = await client.patch(f"/api/content-plan/items/{st}", headers=h, json={"status": "published", "done_qty": 4, "link": "javascript:x"})
    assert r.status_code == 400
    r = await client.patch(f"/api/content-plan/items/{st}", headers=h, json={"status": "published", "done_qty": 4,
                                                                          "link": "https://instagram.com/stories/1eng.kz"})
    assert r.status_code == 200 and r.json()["marked_by"] == "SMM Акмарал"
    r = await client.patch(f"/api/content-plan/items/{items[1]['id']}", headers=h, json={"status": "published"})
    assert r.status_code == 400  # owner 17.12.2026: «вышло» needs a link
    r = await client.patch(f"/api/content-plan/items/{items[1]['id']}", headers=h,
                           json={"status": "published", "link": "https://www.instagram.com/stories/1eng.kz/1"})
    assert r.status_code == 400  # a Reels line needs a Reels link
    await client.patch(f"/api/content-plan/items/{items[1]['id']}", headers=h,
                       json={"status": "published", "link": "https://www.instagram.com/reel/AbC1/"})
    wk = (await client.get(f"/api/content-plan?week={(MON + timedelta(days=3)).isoformat()}", headers=h)).json()
    sm = {s["format"]: (s["plan"], s["done"]) for s in wk["summary"]}
    assert sm["Сторис"] == (5, 4) and sm["Reels"] == (1, 1)

    # the same week loaded again: the marks of the same lines stay, a removed line goes
    again = _week()[:2]
    r = await client.post(url + "?commit=true", headers=h, files={"file": ("p.xlsx", _xlsx(again), "application/octet-stream")})
    assert r.json()["saved"] is True and r.json()["replaced"] == 3
    wk = (await client.get("/api/content-plan", headers=h)).json()
    assert [(i["code"], i["status"], i["done_qty"]) for i in wk["items"]] == [("С-1", "published", 4), ("H1", "published", None)]

    # a sales manager has no access; a branch admin sees but does not load
    assert (await client.get("/api/content-plan", headers=await login(client, sales.phone))).status_code == 403
    adm = await make_staff(db, "branch_admin", ["Янги шахар"], "+77020001503", "Админ")
    ah = await login(client, adm.phone)
    assert (await client.get("/api/content-plan", headers=ah)).json()["can_edit"] is False
    assert (await client.get("/api/content-plan/template", headers=ah)).content[:2] == b"PK"


async def test_bad_files_are_refused_with_reasons(client, db, owner_h):
    url = "/api/content-plan/import"

    async def up(data):
        return (await client.post(url + "?commit=true", headers=owner_h, files={"file": ("x.xlsx", data, "application/octet-stream")})).json()

    assert (await up(b"not excel"))["errors"] == ["Это не файл Excel (.xlsx)"]
    assert "Код" in (await up(_xlsx([], head=["Дата", "Формат", "Тема"])))["errors"][0]
    rows = _week()
    rows[1][5] = "С-1"  # the same code twice in a week
    rows[2][0] = None
    out = await up(_xlsx(rows))
    assert out["saved"] is False and len(out["errors"]) == 2
    assert any("Строка 4" in e and "Дата" in e for e in out["errors"]) and any("С-1" in e for e in out["errors"])
    assert date.fromisoformat((await client.get("/api/content-plan", headers=owner_h)).json()["week_start"]) == MON
