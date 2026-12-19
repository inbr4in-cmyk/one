"""ТЗ SMM v5 п. 6.3, 9, 15 (owner 19.12.2026): weekly statistics, competitors, live streams of the plan."""
import json
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select

from app.models import ContentPlanItem
from app.models.plan import SmmMedia, SmmStat
from app.services import meta, smm
from tests.conftest import login, make_staff

DAY = date(2026, 12, 17)  # Thursday, week of 14.12


async def test_import_and_manual_numbers(db, client, owner_h, tmp_path):
    f = tmp_path / "smm.json"
    f.write_text(json.dumps({
        "stats": [{"week_start": "2026-12-07", "platform": "Instagram ", "followers": "15.400", "posts": 10, "reach": 522000,
                   "views": 52000, "likes": 3400, "comments": 261, "saves": 140, "shares": 97, "check": "проверить: просмотров в 10 раз меньше охвата"},
                  {"week_start": "2026-12-07", "platform": "Tik tok", "followers": "27.500", "posts": 2, "reach": 42500, "views": 68355,
                   "likes": 500, "comments": 20, "saves": 0, "shares": 20},
                  {"week_start": "2026-11-30", "platform": "Instagram", "followers": 1}],
        "competitors": [{"report_date": "2026-12-15", "competitor": "Study Link", "news": "Скидки до 40%", "takeaway": "Качество",
                         "source": "https://studylink.kz/shymkent", "trend": "—"},
                        {"report_date": "2026-12-01", "competitor": "Old", "news": "до 07.12"}]}, ensure_ascii=False))
    assert (await smm.import_file(db, str(f), False))["stats_added"] == 2
    out = await smm.import_file(db, str(f), True)
    assert out == {"stats_added": 2, "stats_skipped": 0, "competitors_added": 1, "competitors_skipped": 0, "saved": True}
    assert (await smm.import_file(db, str(f), True))["stats_skipped"] == 2  # a second run adds nothing
    r = (await client.get("/api/smm/stats?week=2026-12-09", headers=owner_h)).json()
    ig = r["rows"][0]
    assert r["week_start"] == "2026-12-07" and ig["followers"] == 15400 and ig["check"].startswith("проверить")
    assert r["rows"][1]["platform"] == "TikTok" and r["rows"][1]["views"] == 68355
    # a person types a number: the platform no longer changes it
    row = await db.scalar(select(SmmStat).where(SmmStat.platform == "Instagram"))
    smm.put_auto(row, {"likes": 1, "followers": 2})
    assert row.likes == 3400 and row.followers == 15400
    x = await client.put("/api/smm/stats", headers=owner_h, json={"week_start": "2026-12-07", "platform": "Instagram", "followers": 15400,
                                                                 "posts": 10, "reach": 522000, "views": 520000, "likes": 3400})
    assert x.status_code == 200 and x.json()["views"] == 520000 and x.json()["check"] is None
    assert (await client.put("/api/smm/stats", headers=owner_h, json={"week_start": "2026-11-30", "platform": "Instagram"})).status_code == 400
    c = (await client.get("/api/smm/competitors", headers=owner_h)).json()
    assert [x["competitor"] for x in c["rows"]] == ["Study Link"] and c["names"] == ["Study Link"]


async def test_competitors_rights(db, client, owner_h):
    await make_staff(db, "smm", ["Янги шахар"], "+77020001901", "SMM Дана")
    await make_staff(db, "teacher", ["Янги шахар"], "+77020001902", "Учитель")
    h = await login(client, "+77020001901")
    body = {"report_date": "2026-12-15", "competitor": "London Academy", "news": "Акция для детей", "unconfirmed": True,
            "source": "https://www.instagram.com/p/x/"}
    r = await client.post("/api/smm/competitors", headers=h, json=body)
    assert r.status_code == 201 and r.json()["unconfirmed"] is True
    cid = r.json()["id"]
    assert (await client.put(f"/api/smm/competitors/{cid}", headers=h, json={**body, "news": "Акция 23 000"})).json()["news"] == "Акция 23 000"
    assert (await client.post("/api/smm/competitors", headers=h, json={**body, "report_date": "2026-12-01"})).status_code == 400
    th = await login(client, "+77020001902")
    assert (await client.get("/api/smm/competitors", headers=th)).status_code == 403
    assert (await client.delete(f"/api/smm/competitors/{cid}", headers=h)).status_code == 204
    assert (await client.get("/api/smm/competitors?competitor=London Academy", headers=owner_h)).json()["rows"] == []


async def test_instagram_counts_the_week(db, client, owner_h, monkeypatch):
    async def accounts(client_):
        return [{"id": "1", "username": "1eng.kz", "token": "x"}], []

    async def recent(client_, acc, since, pages=6, fields="", stories=True):
        assert "like_count" in fields and stories is False
        return [{"id": "m1", "media_product_type": "REELS", "timestamp": "2026-12-15T12:40:00+0000", "permalink": "https://www.instagram.com/reel/A/",
                 "like_count": 120, "comments_count": 7, "caption": "H2"},
                {"id": "m2", "media_product_type": "FEED", "timestamp": "2026-12-16T07:30:00+0000", "permalink": "https://www.instagram.com/p/B/",
                 "like_count": 40, "comments_count": 1},
                {"id": "m0", "media_product_type": "FEED", "timestamp": "2026-12-10T07:30:00+0000", "like_count": 5}], []

    async def followers(client_, acc):
        return 15480

    monkeypatch.setattr(meta, "ig_accounts", accounts)
    monkeypatch.setattr(meta, "ig_recent", recent)
    monkeypatch.setattr(meta, "ig_followers", followers)
    monkeypatch.setattr(smm, "today", lambda: DAY)
    db.add(ContentPlanItem(week_start=date(2026, 12, 14), day=date(2026, 12, 15), time_text="17:40", account="@1eng.kz", format="Reels",
                           qty=1, code="H2", topic="IELTS", rubric="IELTS", lang="RU", status="published", link="https://www.instagram.com/reel/A/?igsh=1"))
    await db.commit()
    assert (await smm.refresh(db))["media"] == 3
    await smm.refresh(db)  # twice: rows are updated, not doubled
    assert len(list(await db.scalars(select(SmmMedia)))) == 3
    w = await db.scalar(select(SmmStat).where(SmmStat.week_start == date(2026, 12, 14)))
    assert (w.followers, w.posts, w.likes, w.comments, w.reach) == (15480, 2, 160, 8, None) and set(w.auto) == {"followers", "posts", "likes", "comments"}
    prev = await db.scalar(select(SmmStat).where(SmmStat.week_start == date(2026, 12, 7)))
    assert prev.posts == 1 and prev.followers is None
    r = (await client.get("/api/smm/stats?week=2026-12-14", headers=owner_h)).json()
    assert r["top"][0]["likes"] == 120 and {"kind": "rubric", "name": "IELTS", "posts": 1, "likes": 120} in r["avg"]
    assert len(r["history"]) == 2


async def test_live_stream_found_or_missing(db, monkeypatch):
    await make_staff(db, "smm", ["Янги шахар"], "+77020001903", "SMM Дана")
    d = date(2026, 12, 18)
    live = ContentPlanItem(week_start=date(2026, 12, 14), day=d, time_text="15:00", account="@1eng.kz", format="Эфир", qty=1, code="Э",
                           topic="Урок изнутри", status="planned")
    db.add(live)
    await db.commit()
    monkeypatch.setattr(smm, "today", lambda: d)
    monkeypatch.setattr(meta, "ig_token", lambda: "x")

    async def accounts(client_):
        return [{"id": "1", "username": "1eng.kz", "token": "x"}], []
    monkeypatch.setattr(meta, "ig_accounts", accounts)
    sent = []

    async def notify(db_, uid, kind, title, body=None, link=None, meta_=None):
        sent.append((uid, title))
        return True
    monkeypatch.setattr("app.services.messaging.notify_user", notify)

    async def none(client_, acc):
        return [], None
    monkeypatch.setattr(meta, "ig_live", none)
    monkeypatch.setattr(smm, "now", lambda: datetime(2026, 12, 18, 10, 10, tzinfo=UTC))  # 15:10: not yet late
    assert (await smm.live_check(db))["alerts"] == 0
    monkeypatch.setattr(smm, "now", lambda: datetime(2026, 12, 18, 10, 31, tzinfo=UTC))  # 15:31: no stream
    assert (await smm.live_check(db))["alerts"] == 1 and sent and "Эфир Э" in sent[0][1]

    async def on(client_, acc):
        return [{"id": "L1"}], None
    monkeypatch.setattr(meta, "ig_live", on)
    assert (await smm.live_check(db))["found"] == 1
    await db.refresh(live)
    assert live.status == "published" and live.note.startswith(smm.LIVE)
