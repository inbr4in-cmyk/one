"""Owner, 04.12.2026: «О нас» from Word files, «Новости и объявления» with a notice to everyone, the student's map
of courses and the Speaking Club timetable of the student's branch."""
import io
import zipfile
from datetime import timedelta

from sqlalchemy import select

from app.models import Level, Notification, Student, User
from app.services.clock import now, today
from tests.conftest import login, make_staff
from tests.test_chats import _portal_login
from tests.test_core_learning import YANGI, _lesson_now, _setup, _student

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def _docx(body: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document {W}><w:body>{body}</w:body></w:document>')
        z.writestr("word/_rels/document.xml.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Target="https://go.2gis.com/x" TargetMode="External"/>'
                   '<Relationship Id="rId2" Target="javascript:alert(1)" TargetMode="External"/></Relationships>')
    return buf.getvalue()


BODY = ('<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>О школе</w:t></w:r></w:p>'
        '<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Миссия:</w:t></w:r><w:r><w:t xml:space="preserve"> учить</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="2"/></w:numPr></w:pPr><w:r><w:t>Раз</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="2"/></w:numPr></w:pPr><w:r><w:t>Два</w:t></w:r></w:p>'
        '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Север</w:t></w:r></w:p></w:tc><w:tc><w:p><w:hyperlink r:id="rId1"><w:r><w:t>2GIS</w:t></w:r></w:hyperlink>'
        '<w:hyperlink r:id="rId2"><w:r><w:t>bad</w:t></w:r></w:hyperlink></w:p></w:tc></w:tr></w:tbl>')


async def test_about_page_is_read_from_a_word_file(client, db, owner_h):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    th = await login(client, teacher.phone)
    up = {"file": ("about.docx", _docx(BODY), DOCX)}
    assert (await client.post("/api/about", headers=th, files=up)).status_code == 403
    assert (await client.post("/api/about", headers=owner_h, files={"file": ("x.docx", b"not a zip", DOCX)})).status_code == 400
    r = await client.post("/api/about", headers=owner_h, files=up)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["title"] == "О школе"
    kinds = [b["t"] for b in d["blocks"]]
    assert kinds == ["h", "p", "list", "table"]
    assert d["blocks"][1]["runs"] == [{"text": "Миссия:", "b": True}, {"text": " учить"}]
    assert len(d["blocks"][2]["items"]) == 2
    cell = d["blocks"][3]["rows"][0][1]
    assert cell[0] == {"text": "2GIS", "href": "https://go.2gis.com/x"} and "href" not in cell[1]  # only http links are kept
    seen = (await client.get("/api/about", headers=th)).json()
    assert [x["id"] for x in seen["docs"]] == [d["id"]] and seen["can_edit"] is False
    r = await client.put(f"/api/about/{d['id']}/file", headers=owner_h, files={
        "file": ("new.docx", _docx('<w:p><w:r><w:t>Новый текст</w:t></w:r></w:p>'), DOCX)})
    assert r.status_code == 200 and r.json()["blocks"] == [{"t": "p", "runs": [{"text": "Новый текст"}]}]
    assert (await client.delete(f"/api/about/{d['id']}", headers=owner_h)).status_code == 204
    assert (await client.get("/api/about", headers=owner_h)).json()["docs"] == []


async def test_news_reach_everyone_they_are_for(client, db, owner_h):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    s = await _student(db, client, owner_h, bid, "Новость Ученик", "+77054040401")
    office = await make_staff(db, "office_manager", [YANGI], "+77030000442", "Офис Новости")
    oh = await login(client, office.phone)
    assert (await client.post("/api/news", headers=oh, json={"title": "Привет", "body": "Текст"})).status_code == 403
    r = await client.post("/api/news", headers=owner_h, json={"kind": "announcement", "title": "Каникулы", "body": "Школа закрыта 16 декабря"})
    assert r.status_code == 201, r.text
    nid = r.json()["id"]
    parent_ids = set(await db.scalars(select(User.id).where(User.kind == "parent")))
    got = {n.user_id: n for n in await db.scalars(select(Notification).where(Notification.kind == "news"))}
    assert teacher.id in got and office.id in got and parent_ids and parent_ids <= set(got)
    assert got[teacher.id].title == "Объявление: Каникулы" and got[teacher.id].link == f"/news?id={nid}"
    assert got[next(iter(parent_ids))].link == f"/portal/news?id={nid}"
    assert r.json()["notified"] == len(got)
    # for staff only: parents are not told and do not see it
    r = await client.post("/api/news", headers=owner_h, json={"title": "Планёрка", "body": "В 9:00", "audience": "staff"})
    sid = r.json()["id"]
    told = set(await db.scalars(select(Notification.user_id).where(Notification.link.like(f"%id={sid}"))))
    assert teacher.id in told and not told & parent_ids
    items = (await client.get("/api/news", headers=oh)).json()
    assert [x["id"] for x in items["items"]] == [sid, nid] and items["can_create"] is False and not items["items"][0]["can_edit"]
    assert (await client.get("/api/news?kind=announcement", headers=oh)).json()["items"][0]["id"] == nid
    assert (await client.patch(f"/api/news/{nid}", headers=owner_h, json={"body": "Школа закрыта 16–17 декабря"})).json()["body"].endswith("17 декабря")
    assert (await client.delete(f"/api/news/{sid}", headers=oh)).status_code == 403
    assert (await client.delete(f"/api/news/{sid}", headers=owner_h)).status_code == 204
    assert [x["id"] for x in (await client.get("/api/news", headers=oh)).json()["items"]] == [nid]
    # the parent reads it in the cabinet: news for everyone, not the staff's
    pa = await _portal_login(db, client, s["guardians"][0]["user_id"])
    seen = (await client.get("/api/news", headers=pa)).json()
    assert [x["id"] for x in seen["items"]] == [nid] and seen["can_create"] is False and seen["items"][0]["author"] is None
    assert (await client.post("/api/news", headers=pa, json={"title": "Я", "body": "родитель"})).status_code == 403


async def test_student_map_shows_the_stage_and_the_finish(client, db, owner_h):
    bid, teacher, room, g = await _setup(db, client, owner_h)
    s = await _student(db, client, owner_h, bid, "Карта Ученик", "+77054040402")
    await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"]})
    lesson = await _lesson_now(db, g, teacher, room)
    r = await client.put(f"/api/lessons/{lesson.id}/attendance", headers=owner_h, json={"topic": "Тема урока", "marks": [{"student_id": s["id"], "status": "present"}]})
    assert r.status_code == 200, r.text
    m = (await client.get(f"/api/students/{s['id']}/map", headers=owner_h)).json()
    cur = next(x for x in m["levels"] if x["state"] == "current")
    lv = await db.get(Level, g["level_id"])
    assert cur["id"] == lv.id == m["current_level_id"] and cur["group"] == "EL-5"
    states = [x["state"] for x in m["levels"]]
    assert states == sorted(states, key=["done", "current", "next"].index)  # passed, then now, then ahead
    assert 0 <= cur["lessons_done"] <= cur["lessons"] and cur["finish_on"] > today().isoformat()
    dates = [x["finish_on"] for x in m["levels"] if x["state"] != "done"]
    assert dates == sorted(dates) and m["finish_on"] == dates[-1] and m["per_week"] == 3
    # a teacher sees the map of his student; a student without a course has an empty one
    th = await login(client, teacher.phone)
    assert (await client.get(f"/api/students/{s['id']}/map", headers=th)).status_code == 200
    pa = await _portal_login(db, client, s["guardians"][0]["user_id"])
    mine = (await client.get(f"/api/portal/students/{s['id']}/map", headers=pa)).json()
    assert mine["current_level_id"] == lv.id and mine["levels"] == m["levels"]
    assert (await client.get(f"/api/portal/students/{s['id'] + 999}/map", headers=pa)).status_code == 404
    st = await db.get(Student, s["id"])
    st.level_id = None
    await db.flush()
    assert (await client.get(f"/api/students/{s['id']}/map", headers=owner_h)).json()["levels"] == []


async def test_speaking_club_of_the_branch(client, db, owner_h):
    from app.modules.school import clubs
    bid, teacher, room, g = await _setup(db, client, owner_h)
    r = await client.post("/api/groups", headers=owner_h, json={
        "name": "Speaking Club", "branch_id": bid, "teacher_id": teacher.id, "room_id": room.id, "kind": "club"})
    assert r.status_code == 201, r.text
    club = r.json()
    from app.models import Lesson
    db.add(Lesson(branch_id=bid, group_id=club["id"], teacher_id=teacher.id, room_id=room.id,
                  starts_at=now() + timedelta(days=1), ends_at=now() + timedelta(days=1, hours=1)))
    await _lesson_now(db, g, teacher, room)  # an ordinary lesson is not a club
    await db.flush()
    rows = await clubs(db, bid, today(), 14)
    assert [x["group"] for x in rows] == ["Speaking Club"] and rows[0]["club"] is True
    assert await clubs(db, bid + 1000, today(), 14) == []
    s = await _student(db, client, owner_h, bid, "Клуб Ученик", "+77054040403")
    pa = await _portal_login(db, client, s["guardians"][0]["user_id"])
    got = (await client.get(f"/api/portal/students/{s['id']}/clubs", headers=pa)).json()
    assert [x["group"] for x in got] == ["Speaking Club"]  # of his branch, though he is not in the group
    assert (await client.get(f"/api/portal/students/{s['id']}/clubs", headers=owner_h)).status_code == 404


async def test_news_with_a_photo_and_a_file(client, db, owner_h):
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
    r = await client.post("/api/files", headers=owner_h, files={"file": ("photo.png", png, "image/png")})
    assert r.status_code == 201, r.text
    photo = r.json()["key"]
    r = await client.post("/api/files", headers=owner_h, files={"file": ("Расписание.pdf", b"%PDF-1.4 test", "application/pdf")})
    pdf = r.json()["key"]
    body = {"title": "Новогодний концерт", "body": "Программа во вложении", "files": [
        {"key": photo, "name": "photo.png"}, {"key": pdf, "name": "Расписание.pdf"}, {"key": photo, "name": "photo.png"}]}
    r = await client.post("/api/news", headers=owner_h, json=body)
    assert r.status_code == 201, r.text
    got = r.json()["files"]
    assert [(f["name"], f["kind"]) for f in got] == [("photo.png", "image"), ("Расписание.pdf", "file")]  # the same file once
    assert got[0]["size"] == len(png) and got[0]["url"].startswith(f"/api/files/{photo}?")
    assert (await client.get(got[1]["url"])).content == b"%PDF-1.4 test"  # the link opens without a login, by its signature
    nid = r.json()["id"]
    listed = (await client.get("/api/news", headers=owner_h)).json()["items"][0]
    assert listed["id"] == nid and len(listed["files"]) == 2
    # a file that was never uploaded is refused; the text alone can be edited without touching the files
    bad = await client.post("/api/news", headers=owner_h, json={"title": "Нет файла", "body": "x", "files": [{"key": "nosuchfile.png", "name": "a.png"}]})
    assert bad.status_code == 400
    r = await client.patch(f"/api/news/{nid}", headers=owner_h, json={"title": "Концерт"})
    assert r.status_code == 200 and len(r.json()["files"]) == 2
    r = await client.patch(f"/api/news/{nid}", headers=owner_h, json={"files": [{"key": pdf, "name": "Программа.pdf"}]})
    assert [f["name"] for f in r.json()["files"]] == ["Программа.pdf"]
    too_many = [{"key": pdf, "name": f"{i}.pdf"} for i in range(11)]
    assert (await client.post("/api/news", headers=owner_h, json={"title": "Много", "body": "x", "files": too_many})).status_code == 422

