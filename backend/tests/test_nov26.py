"""WhatsApp linked by QR (owner, 25.11.2026): only incoming chats and managers' manual answers go through the link."""
import json
from datetime import timedelta

from sqlalchemy import delete, select

from app.core.config import get_settings
from app.models import Conversation, ExternalMessage
from app.services import meta, wa_bridge
from app.services.clock import now
from tests.conftest import login, make_staff

SECRET = "b" * 40
URL = "/api/webhooks/wa-bridge"
JH = {"Content-Type": "application/json"}


def _on(monkeypatch, state="open", lines=(0,)):
    monkeypatch.setattr(get_settings(), "wa_bridge_url", "http://127.0.0.1:8720")
    monkeypatch.setattr(get_settings(), "wa_bridge_secret", SECRET)
    calls = []

    async def fake(method, path, json=None, timeout=20):
        calls.append((method, path, json))
        if path == "/send":
            return {"id": f"OUT{len(calls)}"}
        if path == "/logout":
            return {"state": "off"}
        one = {"state": state if path == "/status" else "qr", "qr": "2@qr-data", "me": {"phone": "77000000000", "name": "One"},
               "linked_at": 1795000000, "pending": 0, "last_close": None}
        return {"lines": {str(n): one for n in lines}} if path == "/status" else one
    monkeypatch.setattr(wa_bridge, "_call", fake)
    wa_bridge.forget()
    return calls


def _ev(type_, mid, chat, text, **kw):
    return {"type": type_, "id": mid, "chat": chat, "phone": chat if chat.isdigit() else None, "name": "Айгерим", "kind": "text",
            "text": text, "ts": int(now().timestamp()), **kw}


async def _post(client, events, **headers):
    return await client.post(URL, content=json.dumps({"events": events}), headers={**JH, **headers})


async def test_link_webhook_takes_messages_only_with_the_secret_and_only_locally(client, db, owner_h, monkeypatch):
    ev = [_ev("in", "A1", "77011117070", "Здравствуйте")]
    assert (await _post(client, ev, **{"X-Bridge-Secret": SECRET})).status_code == 401  # the link is not set up
    _on(monkeypatch)
    assert (await _post(client, ev)).status_code == 401
    assert (await _post(client, ev, **{"X-Bridge-Secret": "x" * 40})).status_code == 401
    assert (await _post(client, ev, **{"X-Bridge-Secret": SECRET, "X-Real-IP": "8.8.8.8"})).status_code == 404  # came through nginx
    for _ in range(2):  # the service repeats a batch after a failure: stored once
        r = await _post(client, ev + [{"type": "in", "id": "bad", "chat": "../x", "text": "?"}, "junk"], **{"X-Bridge-Secret": SECRET})
        assert r.status_code == 200
    conv = (await client.get("/api/inbox/conversations", headers=owner_h)).json()
    assert len(conv) == 1 and conv[0]["channel"] == "whatsapp" and conv[0]["lead"]["full_name"] == "Айгерим"
    assert conv[0]["unread"] == 1 and conv[0]["contact"]["phone"] == "+77011117070"


async def test_manager_answers_through_the_link_without_the_24h_window(client, db, owner_h, monkeypatch):
    calls = _on(monkeypatch)
    h = {"X-Bridge-Secret": SECRET}
    await _post(client, [_ev("in", "B1", "77011117071", "Сколько стоит?"), _ev("in", "B2", "lid:123456789", None, kind="image")], **h)
    convs = {c["contact"]["phone"]: c for c in (await client.get("/api/inbox/conversations", headers=owner_h)).json()}
    assert len(convs) == 2 and convs[None]["last_preview"] == "Фото"  # WhatsApp hid the number: the chat still works
    cid = convs["+77011117071"]["id"]
    conv = await db.get(Conversation, cid)
    conv.last_inbound_at = now() - timedelta(days=3)
    await db.commit()
    assert (await client.get(f"/api/inbox/conversations/{cid}", headers=owner_h)).json()["in_window"] is True

    async def no_meta(*a, **k):
        raise AssertionError("an answer must not go through Meta while the link is on")
    monkeypatch.setattr(meta, "_post", no_meta)
    r = await client.post(f"/api/inbox/conversations/{cid}/messages", headers=owner_h, json={"text": "Добрый день!"})
    assert r.status_code == 201 and r.json()["status"] == "sent", r.text
    assert calls[-1] == ("POST", "/send", {"line": 0, "to": "77011117071", "text": "Добрый день!"})
    r = await client.post(f"/api/inbox/conversations/{convs[None]['id']}/messages", headers=owner_h, json={"text": "Здравствуйте"})
    assert r.status_code == 201 and calls[-1][2]["to"] == "lid:123456789", r.text

    # typed on the phone: shown in a chat the site has, never opens a chat with somebody the school does not know
    r = await _post(client, [_ev("out", "B3", "77011117071", "Ответ с телефона"), _ev("out", "B4", "77770001122", "Личное")], **h)
    assert r.json()["stored"] == 1
    texts = list(await db.scalars(select(ExternalMessage.text).where(ExternalMessage.conversation_id == cid).order_by(ExternalMessage.id)))
    assert texts == ["Сколько стоит?", "Добрый день!", "Ответ с телефона"]
    assert await db.scalar(select(ExternalMessage.id).where(ExternalMessage.text == "Личное")) is None

    # the link dropped: the usual 24 h rule is back and nothing is sent
    _on(monkeypatch, state="connecting")
    r = await client.post(f"/api/inbox/conversations/{cid}/messages", headers=owner_h, json={"text": "Ещё"})
    assert r.status_code == 409


async def test_notifications_and_login_codes_never_use_the_link(client, db, owner_h, monkeypatch):
    calls = _on(monkeypatch)
    assert meta.wa_configured() is False
    res = await meta.wa_send_text("+77011117072", "Напоминание об уроке")
    assert res.ok is False or not any(c[1] == "/send" for c in calls)
    assert not any(c[1] == "/send" for c in calls)


async def test_only_the_owner_links_and_unlinks(client, db, owner_h, monkeypatch):
    r = await client.get("/api/settings/whatsapp-link", headers=owner_h)
    assert r.json() and all(x["state"] == "disabled" and x["qr"] is None for x in r.json())
    assert (await client.post("/api/settings/whatsapp-link/connect", headers=owner_h)).status_code == 409
    calls = _on(monkeypatch, state="qr")
    r = await client.post("/api/settings/whatsapp-link/connect", headers=owner_h)
    assert r.status_code == 200 and r.json()["qr"] == "2@qr-data" and r.json()["can_manage"] is True
    await make_staff(db, "branch_admin", ["Север"], "+77052228801", "Админ Филиала")
    await db.commit()
    bh = await login(client, "+77052228801")
    r = await client.get("/api/settings/whatsapp-link", headers=bh)
    assert r.status_code in (200, 403) and (r.status_code == 403 or all(x["qr"] is None for x in r.json()))
    assert (await client.post("/api/settings/whatsapp-link/connect", headers=bh)).status_code == 403
    assert (await client.post("/api/settings/whatsapp-link/disconnect", headers=bh)).status_code == 403
    r = await client.post("/api/settings/whatsapp-link/disconnect", headers=owner_h)
    assert r.status_code == 200 and r.json()["state"] == "off" and ("POST", "/logout", {"line": 0}) in calls


async def test_each_branch_has_its_own_whatsapp_number(client, db, owner_h, monkeypatch):
    """Owner, 27.11.2026: a number per branch. The lead gets the branch of the number, the answer leaves from it."""
    from app.models import Lead
    from tests.conftest import branch_id

    north, south = await branch_id(db, "Север"), await branch_id(db, "Янги шахар")
    calls = _on(monkeypatch, lines=(north, south))
    h = {"X-Bridge-Secret": SECRET}
    r = await _post(client, [_ev("in", "L1", "77011118001", "Запишите на пробный", line=north),
                             _ev("in", "L2", "77011118002", "Здравствуйте", line=south),
                             _ev("in", "L3", "77011118001", "И к вам тоже", line=south),  # the same person, the other branch
                             _ev("in", "L4", "77011118003", "?", line=999999)], **h)  # a number of no branch
    assert r.json()["stored"] == 4
    convs = (await client.get("/api/inbox/conversations", headers=owner_h)).json()
    by = {(c["contact"]["phone"], c["wa_line"]): c for c in convs}
    assert set(by) == {("+77011118001", north), ("+77011118002", south), ("+77011118001", south), ("+77011118003", 999999)}
    assert by[("+77011118001", north)]["branch_id"] == north and by[("+77011118002", south)]["branch_id"] == south
    assert by[("+77011118001", south)]["branch_id"] == south and by[("+77011118003", 999999)]["branch_id"] is None
    lead = await db.get(Lead, by[("+77011118001", north)]["lead"]["id"])
    assert lead.branch_id == north and by[("+77011118001", south)]["lead"]["id"] == lead.id  # one card for one person

    r = await client.post(f"/api/inbox/conversations/{by[('+77011118002', south)]['id']}/messages", headers=owner_h, json={"text": "Добрый день"})
    assert r.status_code == 201 and calls[-1] == ("POST", "/send", {"line": south, "to": "77011118002", "text": "Добрый день"})
    # typed on the phone of the northern branch: lands in that branch's chat only
    await _post(client, [_ev("out", "L5", "77011118001", "С телефона Севера", line=north)], **h)
    texts = list(await db.scalars(select(ExternalMessage.text).where(
        ExternalMessage.conversation_id == by[("+77011118001", north)]["id"]).order_by(ExternalMessage.id)))
    assert texts == ["Запишите на пробный", "С телефона Севера"]

    # only one branch is linked now: the other one's chat falls back to the 24 h rule of the official number
    _on(monkeypatch, lines=(south,))
    assert (await client.get(f"/api/inbox/conversations/{by[('+77011118001', north)]['id']}", headers=owner_h)).json()["free_reply"] is False
    cards = (await client.get("/api/settings/whatsapp-link", headers=owner_h)).json()
    assert {(x["line"], x["state"]) for x in cards} >= {(north, "off"), (south, "open")} and all(x["line"] for x in cards)
    assert (await client.post("/api/settings/whatsapp-link/connect", headers=owner_h, json={"line": 424242})).status_code == 404
    r = await client.post("/api/settings/whatsapp-link/connect", headers=owner_h, json={"line": north})
    assert r.status_code == 200 and r.json()["line"] == north and r.json()["branch"] == "Север"


async def test_official_numbers_of_the_branches(client, db, owner_h, monkeypatch):
    """Meta: several numbers of one WhatsApp account. The webhook says which number got the message."""
    from tests.conftest import branch_id

    north = await branch_id(db, "Север")
    assert (await client.put("/api/settings/wa_numbers", headers=owner_h, json={"value": {str(north): "111222333"}})).status_code == 204
    monkeypatch.setattr(get_settings(), "wa_phone_number_id", "999000")
    monkeypatch.setattr(get_settings(), "wa_access_token", "t" * 30)
    sent = []

    async def fake_post(url, token, payload):
        sent.append(url)
        return meta.SendResult(True, external_id=f"wamid.{len(sent)}")
    monkeypatch.setattr(meta, "_post", fake_post)

    def hook(phone_id, mid, frm):
        return {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": {
            "metadata": {"phone_number_id": phone_id}, "contacts": [{"wa_id": frm, "profile": {"name": "Клиент"}}],
            "messages": [{"from": frm, "id": mid, "timestamp": str(int(now().timestamp())), "type": "text", "text": {"body": "Привет"}}]}}]}]}
    from app.modules.inbox.service import handle_meta_payload

    assert await handle_meta_payload(db, hook("111222333", "wamid.A", "77011119001")) == 1
    assert await handle_meta_payload(db, hook("999000", "wamid.B", "77011119002")) == 1
    await db.commit()
    by = {c["contact"]["phone"]: c for c in (await client.get("/api/inbox/conversations", headers=owner_h)).json()}
    assert by["+77011119001"]["wa_line"] == north and by["+77011119001"]["branch_id"] == north
    assert by["+77011119002"]["wa_line"] is None and by["+77011119002"]["branch_id"] is None
    for phone in ("+77011119001", "+77011119002"):
        assert (await client.post(f"/api/inbox/conversations/{by[phone]['id']}/messages", headers=owner_h, json={"text": "Ответ"})).status_code == 201
    assert sent[0].endswith("/111222333/messages") and sent[1].endswith("/999000/messages")
    # login codes and notifications go from the first number
    await meta.wa_send_text("+77011119003", "Код")
    assert sent[-1].endswith("/999000/messages")


async def test_dashboard_day_counts_left_paused_and_sources_of_the_period(client, db, owner_h):
    """Owner, 26.11.2026: «ушли / на паузе» and lead sources follow the chosen day or month."""
    from datetime import date as _d

    from app.models import Freeze, Lead, Student
    from app.models.learning import StudentStatus
    from app.services.clock import today
    from tests.conftest import branch_id
    from tests.test_core_learning import _student

    bid = await branch_id(db, "Янги шахар")
    a = await _student(db, client, owner_h, bid, "Ушёл Сегодня", "+77052229901")
    b = await _student(db, client, owner_h, bid, "Ушёл Давно", "+77052229902")
    c = await _student(db, client, owner_h, bid, "На Паузе", "+77052229903")
    owner_id = (await client.get("/api/auth/me", headers=owner_h)).json()["id"]
    for sid, back in ((a["id"], 0), (b["id"], 70)):
        s = await db.get(Student, sid)
        s.status, s.left_at = StudentStatus.LEFT, now() - timedelta(days=back)
    db.add(Freeze(student_id=c["id"], starts_on=today() - timedelta(days=2), ends_on=today() + timedelta(days=5), created_by=owner_id))
    await db.commit()
    before = (await client.get(f"/api/dashboard/day?day={today()}", headers=owner_h)).json()
    r = await client.post("/api/crm/leads", headers=owner_h, json={"full_name": "Лид Источник", "phone": "+77052229904", "branch_id": bid, "source": "instagram"})
    assert r.status_code in (200, 201), r.text
    rep = (await client.get(f"/api/dashboard/day?day={today()}", headers=owner_h)).json()
    assert rep["gone"]["left"] == 1 and rep["gone"]["frozen"] == 1
    assert rep["sources"].get("instagram", 0) == before["sources"].get("instagram", 0) + 1
    y = today() - timedelta(days=10)
    old = (await client.get(f"/api/dashboard/day?day={y}", headers=owner_h)).json()
    assert old["gone"]["left"] == 0 and old["gone"]["frozen"] == 0 and old["sources"] == {}
    rows = (await client.get(f"/api/dashboard/students?status=left&day={today()}", headers=owner_h)).json()
    assert [x["full_name"] for x in rows] == ["Ушёл Сегодня"]
    assert len((await client.get("/api/dashboard/students?status=left", headers=owner_h)).json()) == 2
    rows = (await client.get(f"/api/dashboard/students?status=frozen&month={today():%Y-%m}", headers=owner_h)).json()
    assert [x["full_name"] for x in rows] == ["На Паузе"] and _d.fromisoformat(rows[0]["until"]) == today() + timedelta(days=5)


async def test_form_with_many_low_scores_is_saved(client, db, owner_h):
    """Owner, 26.11.2026: the form answered «Некорректные данные…» — the call-today notice was longer than its column."""
    from app.models import Form

    assert (await client.get("/api/forms", headers=owner_h)).status_code == 200  # creates the school's form
    f = await db.scalar(select(Form))
    await make_staff(db, "teacher", ["Янги шахар", "Север"], "+77052230001", "Учитель Анкеты")
    await db.commit()
    pub = (await client.get(f"/api/public/forms/{f.token}")).json()
    answers = {}
    for _ in range(4):  # the route depends on the answers: fill what is asked, lowest marks everywhere
        r = await client.post(f"/api/public/forms/{f.token}", json={"answers": answers})
        if r.status_code == 201:
            break
        for s in f.sections:
            for q in s["questions"]:
                k = q["kind"]
                answers.setdefault(q["id"], "Очень Длинное Имя " * 9 if k == "short" else "+77051230099" if k == "phone" else "текст" if k == "para"
                                   else q["min"] if k == "scale" else {"picked": [0]} if k == "multi"
                                   else pub["branches"][0]["id"] if k == "branch" else (pub["teachers"] or [{"id": None}])[0]["id"] if k == "teacher"
                                   else next((i for i, o in enumerate(q["options"]) if o.get("alert")), 0))
    assert r.status_code == 201, r.text
    row = (await client.get(f"/api/forms/{f.id}/responses", headers=owner_h)).json()
    assert len(row["items"] if isinstance(row, dict) else row) == 1


async def test_students_export_is_for_administrators_only(client, db, owner_h):
    """Owner, 27.11.2026: «Экспорт» in the students list, administrators only; a branch administrator gets his branch."""
    import io

    from openpyxl import load_workbook

    from tests.conftest import branch_id
    from tests.test_core_learning import _student

    north, south = await branch_id(db, "Север"), await branch_id(db, "Янги шахар")
    await _student(db, client, owner_h, north, "Экспорт Северный", "+77052227701")
    await _student(db, client, owner_h, south, "=Экспорт Южный", "+77052227702")
    r = await client.get("/api/students/export.xlsx", headers=owner_h)
    assert r.status_code == 200 and "spreadsheetml" in r.headers["content-type"], r.text
    ws = load_workbook(io.BytesIO(r.content)).active
    names = [row[0].value for row in ws.iter_rows(min_row=2)]
    assert "Экспорт Северный" in names and "=Экспорт Южный" in names
    assert all(c.data_type == "s" for row in ws.iter_rows(min_row=2) for c in row[:1])  # a name is never a formula
    await make_staff(db, "branch_admin", ["Север"], "+77052227703", "Админ Севера")
    await make_staff(db, "teacher", ["Север"], "+77052227704", "Учитель Севера")
    await make_staff(db, "sales", ["Север"], "+77052227705", "Менеджер Севера")
    await db.commit()
    r = await client.get("/api/students/export.xlsx", headers=await login(client, "+77052227703"))
    names = [row[0].value for row in load_workbook(io.BytesIO(r.content)).active.iter_rows(min_row=2)]
    assert r.status_code == 200 and "Экспорт Северный" in names and "=Экспорт Южный" not in names
    for phone in ("+77052227704", "+77052227705"):
        assert (await client.get("/api/students/export.xlsx", headers=await login(client, phone))).status_code == 403
    assert (await client.get("/api/students/export.xlsx")).status_code == 401


async def test_tasks_newest_first_and_complaint_pops_up_for_admins(client, db, owner_h, monkeypatch):
    """Owner, 27.11.2026: tasks by date, the newest on top; a new complaint pops up on the administrators' screens."""
    owner_id = (await client.get("/api/auth/me", headers=owner_h)).json()["id"]
    for title, due in (("Первая", "2026-12-20T10:00:00+05:00"), ("Вторая", None), ("Третья", "2026-12-01T10:00:00+05:00")):
        r = await client.post("/api/tasks", headers=owner_h, json={"title": title, "assignee_ids": [owner_id], "due_at": due})
        assert r.status_code in (200, 201), r.text
    rows = (await client.get("/api/tasks?box=mine", headers=owner_h)).json()["items"]
    assert [x["title"] for x in rows][:3] == ["Третья", "Вторая", "Первая"]
    rows = (await client.get("/api/tasks?box=mine&sort=due", headers=owner_h)).json()["items"]
    assert [x["title"] for x in rows][:3] == ["Третья", "Первая", "Вторая"]

    from app.services import crm
    popped = []

    async def fake_publish(channel, payload):
        popped.append((channel, payload))
    import app.services.realtime as rt
    monkeypatch.setattr(rt, "publish", fake_publish)
    await make_staff(db, "teacher", ["Север"], "+77052226601", "Учитель Жалоба")
    await db.commit()
    th = await login(client, "+77052226601")
    r = await client.post("/api/complaints", headers=th, json={"subject": "Холодно в кабинете", "body": "В кабинете 3 не работает отопление"})
    assert r.status_code in (200, 201), r.text
    assert any(ch == f"user:{owner_id}" and p.get("kind") == "complaint" for ch, p in popped)
    assert (await client.get("/api/complaints", headers=th)).status_code == 403  # the list is for administrators only
    assert crm.alert


async def test_missed_individual_lesson_pays_half_of_its_own_rate_and_old_ones_are_counted_again(client, db, owner_h):
    from app.models import Accrual, Level, Room
    from app.services import plan
    from app.services.payroll import recalc_noshow
    from tests.conftest import branch_id, level_id
    from tests.test_core_learning import _lesson_now, _student

    bid = await branch_id(db, "Янги шахар")
    teachers = [await make_staff(db, "teacher", ["Янги шахар"], f"+7705222801{i}", f"Половина Ставки {i}") for i in range(3)]
    rooms = list(await db.scalars(select(Room).where(Room.branch_id == bid).order_by(Room.id)))
    rooms[1].teacher_rate = 3500
    ele = await level_id(db, "ELE")
    (await db.get(Level, ele)).name = "Elementary"
    await db.flush()
    await plan.seed(db)  # the level has a plan: an individual lesson is saved without picking a row
    lessons = []
    for i, (room, lvl_rate) in enumerate(((rooms[0], None), (rooms[1], None), (rooms[2], 5000))):
        lvl, teacher = ele, teachers[i]
        if lvl_rate:
            lvl = await level_id(db, "PRE")
            (await db.get(Level, lvl)).teacher_rate = lvl_rate
            await db.flush()
        g = (await client.post("/api/groups", headers=owner_h, json={
            "name": f"Индив П{i}", "branch_id": bid, "level_id": lvl, "teacher_id": teacher.id,
            "room_id": room.id, "kind": "individual"})).json()
        s = await _student(db, client, owner_h, bid, f"Не Пришёл {i}", f"+7705222802{i}")
        await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"]})
        lesson = await _lesson_now(db, g, teacher, room)
        lessons.append((lesson.id, s["id"]))

    async def paid(lid):
        a = await db.scalar(select(Accrual).where(Accrual.kind == "lesson", Accrual.ref_id == lid))
        await db.refresh(a)
        return a

    got = []
    for lid, sid in lessons:
        ro = (await client.get(f"/api/lessons/{lid}/attendance", headers=owner_h)).json()
        assert ro["plan_required"] is False
        r = await client.put(f"/api/lessons/{lid}/attendance", headers=owner_h,
                             json={"topic": "Тема урока", "marks": [{"student_id": sid, "status": "absent"}], "reason": "позже"})
        assert r.status_code == 200, r.text
        got.append((await paid(lid)).amount)
    assert got == [1000, 1750, 2500]

    # the lessons counted before the rule: a fixed 1000 each
    for lid, _ in lessons:
        (await paid(lid)).amount = 1000
    await db.commit()
    pre = await recalc_noshow(db, False)
    assert pre["lessons"] == 3 and pre["changed"] == 2 and pre["diff"] == 2250 and pre["applied"] is False
    assert [(await paid(lid)).amount for lid, _ in lessons] == [1000, 1000, 1000]
    done = await recalc_noshow(db, True)
    assert done["diff"] == 2250 and done["by_teacher"] == {"Половина Ставки 1": 750, "Половина Ставки 2": 1500}
    assert [(await paid(lid)).amount for lid, _ in lessons] == [1000, 1750, 2500]
    assert (await recalc_noshow(db, False))["changed"] == 0
    # owner, 30.11.2026: a lesson the student asked off (not charged) still carried the full pay counted the old way
    from app.services.payroll import recalc_absent
    lid, sid = lessons[2]
    r = await client.put(f"/api/lessons/{lid}/attendance", headers=owner_h,
                         json={"topic": "Тема урока", "marks": [{"student_id": sid, "status": "excused"}], "reason": "предупредил"})
    assert r.status_code == 200, r.text
    assert (await paid(lid)).amount == 0
    stale = await paid(lid)
    stale.amount, stale.description = 5000, "Урок Индив П2: 0 уч."
    await db.commit()
    pre = await recalc_absent(db, False)
    assert pre["changed"] == 1 and pre["diff"] == -5000 and (await paid(lid)).amount == 5000
    assert (await recalc_absent(db, True))["by_teacher"] == {"Половина Ставки 2": -5000}
    assert (await paid(lid)).amount == 0 and (await recalc_absent(db, False))["lessons"] == 2



async def test_student_who_left_is_at_once_a_card_in_the_return_funnel(client, db, owner_h):
    from app.models import Lead, LeadStage, Student
    from app.services import retention
    from tests.conftest import branch_id
    from tests.test_core_learning import _student

    bid = await branch_id(db, "Янги шахар")

    async def card(sid):
        rows = list(await db.scalars(select(Lead).where(Lead.student_id == sid).order_by(Lead.id)))
        for x in rows:
            await db.refresh(x)
        return [((await db.get(LeadStage, x.stage_id)).code, x.archived_at is None) for x in rows]

    a = (await _student(db, client, owner_h, bid, "Ушёл Просто", "+77052229001"))["id"]
    b = (await _student(db, client, owner_h, bid, "Ушёл Вернётся", "+77052229002"))["id"]
    c = (await _student(db, client, owner_h, bid, "Ушёл Давно", "+77052229003"))["id"]
    url = "/api/students/{}/leave-decision"
    assert (await client.post(url.format(a), headers=owner_h, json={"left": True, "reason": "переезд"})).status_code == 200
    r = await client.post(url.format(b), headers=owner_h, json={
        "left": True, "reason": "каникулы", "return_on": str((now() + timedelta(days=20)).date())})
    assert r.status_code == 200, r.text
    assert await card(a) == [("left", True)] and await card(b) == [("agreed", True)]
    # the card is on the board of the funnel and is moved like a lead
    board = (await client.get(f"/api/crm/board?pipeline=return&branch_id={bid}", headers=owner_h)).json()
    names = [x["full_name"] for col in board["columns"] for x in col["leads"]]
    assert "Ушёл Просто" in names and "Ушёл Вернётся" in names
    # a reason typed again does not make a second card
    assert (await client.post(url.format(a), headers=owner_h, json={"left": True, "reason": "переезд в Алматы"})).status_code == 200
    assert await card(a) == [("left", True)]
    # stays after all: the card leaves the funnel; leaves again: a new one
    assert (await client.post(url.format(a), headers=owner_h, json={"left": False, "reason": "передумал"})).status_code == 200
    assert await card(a) == [("left", False)]
    assert (await client.post(url.format(a), headers=owner_h, json={"left": True, "reason": "всё же ушёл"})).status_code == 200
    assert await card(a) == [("left", False), ("left", True)]

    # the student's own lead link is not touched; a payment of a student who left moves the card to «Оплатил»
    assert (await db.get(Student, b)).lead_id is None
    from tests.conftest import level_id
    r = await client.post("/api/payments", headers=owner_h, json={"student_id": b, "level_id": await level_id(db, "ELE"), "lessons": 12, "method": "cash"})
    assert r.status_code in (200, 201), r.text
    assert await card(b) == [("paid", True)] and (await db.get(Student, b)).lead_id is None

    # those who left before the funnel: preview changes nothing, the fix makes the cards once
    st = await db.get(Student, c)
    st.status, st.left_at, st.leave_reason = "left", now() - timedelta(days=10), "дорого"
    await db.commit()
    pre = await retention.left_to_funnel(db, False)
    assert pre["left"] == 2 and pre["new"] == 1 and pre["had_card"] == 1 and pre["applied"] is False
    assert await card(c) == []
    done = await retention.left_to_funnel(db, True)
    assert done["new"] == 1 and "дорого" in done["lines"][0] and await card(c) == [("left", True)]
    assert (await retention.left_to_funnel(db, False))["new"] == 0


async def test_reports_of_managers_and_teachers_for_administrators(client, db, owner_h):
    from app.models import Accrual
    from app.services.clock import today
    from tests.conftest import branch_id
    from tests.test_core_learning import _lesson_now, _setup, _student

    bid, teacher, room, g = await _setup(db, client, owner_h)
    s = await _student(db, client, owner_h, bid, "Отчёт Ученик", "+77052229101")
    await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"]})
    lesson = await _lesson_now(db, g, teacher, room)
    r = await client.put(f"/api/lessons/{lesson.id}/attendance", headers=owner_h,
                         json={"topic": "Тема урока", "marks": [{"student_id": s["id"], "status": "present"}], "reason": "позже"})
    assert r.status_code == 200, r.text
    rep = (await client.get("/api/reports/teachers", headers=owner_h)).json()
    row = next(x for x in rep["rows"] if x["user_id"] == teacher.id)
    paid = await db.scalar(select(Accrual.amount).where(Accrual.kind == "lesson", Accrual.ref_id == lesson.id))
    assert row["planned"] == 1 and row["held"] == 1 and row["held_pct"] == 100 and row["attendance_pct"] == 100
    assert row["pay_lessons"] == paid == row["pay_total"] and rep["total"]["held"] == 1
    one = (await client.get(f"/api/reports/teachers?teacher_id={teacher.id}", headers=owner_h)).json()
    assert len(one["rows"]) == 1 and len(one["people"]) >= 1
    old = (await client.get("/api/reports/teachers?date_from=2026-01-01&date_to=2026-01-31", headers=owner_h)).json()
    assert old["rows"] == []

    sales = await make_staff(db, "sales", ["Янги шахар"], "+77052229102", "Отчёт Менеджер")
    h = await login(client, "+77052229102")
    lead = (await client.post("/api/crm/leads", headers=h, json={"full_name": "Лид Отчёта", "branch_id": bid, "phone": "+77052229103"})).json()
    r = await client.post(f"/api/crm/leads/{lead['id']}/events", headers=h, json={"kind": "call", "text": "позвонил", "result": "thinking"})
    assert r.status_code in (200, 201), r.text
    rep = (await client.get(f"/api/reports/managers?date_from={today()}&date_to={today()}", headers=owner_h)).json()
    row = next(x for x in rep["rows"] if x["user_id"] == sales.id)
    assert row["new"] == 1 and row["worked"] == 1 and row["actions"] == 1 and row["paid"] == 0 and row["conversion"] == 0
    assert (await client.get(f"/api/reports/managers?manager_id={sales.id}", headers=owner_h)).json()["total"]["new"] == 1
    x = await client.get("/api/reports/managers.xlsx", headers=owner_h)
    assert x.status_code == 200 and x.content[:2] == b"PK"
    # not for a manager or a teacher
    assert (await client.get("/api/reports/managers", headers=h)).status_code == 403
    assert (await client.get("/api/reports/teachers", headers=h)).status_code == 403


async def test_dashboard_control_pause_reason_months_and_training_for_admins(client, db, owner_h):
    """Owner, 27.11.2026: the pause reason in the table; teachers who did not mark attendance; overdue tasks by person;
    months with the school in the students list; only administrators change the staff training."""
    from app.models import Freeze, Lesson, Student, Task, TaskAssignee
    from app.services.clock import today
    from tests.test_core_learning import _setup, _student

    bid, teacher, room, g = await _setup(db, client, owner_h)
    owner_id = (await client.get("/api/auth/me", headers=owner_h)).json()["id"]
    s = await _student(db, client, owner_h, bid, "Пауза Причина", "+77052228801")
    st = await db.get(Student, s["id"])
    st.contract_date = today() - timedelta(days=100)
    db.add(Freeze(student_id=s["id"], starts_on=today() - timedelta(days=1), ends_on=today() + timedelta(days=9), reason="Уехал к бабушке", created_by=owner_id))
    from datetime import time as _t

    from app.services.clock import at_local

    start = max(now() - timedelta(hours=3), at_local(today(), _t(0)))  # today by the school's clock, already over
    db.add(Lesson(branch_id=g["branch_id"], group_id=g["id"], level_id=g["level_id"], teacher_id=teacher.id, room_id=room.id,
                  starts_at=start, ends_at=start + timedelta(minutes=1)))
    t = Task(title="Позвонить родителю", creator_id=owner_id, branch_id=bid, due_at=now() - timedelta(hours=5))
    db.add(t)
    await db.flush()
    db.add(TaskAssignee(task_id=t.id, user_id=owner_id))
    await db.commit()

    rows = (await client.get(f"/api/dashboard/students?status=frozen&day={today()}", headers=owner_h)).json()
    assert rows[0]["reason"] == "Уехал к бабушке" and rows[0]["since"] == str(today() - timedelta(days=1))
    rep = (await client.get(f"/api/dashboard/day?day={today()}", headers=owner_h)).json()
    mine = next(x for x in rep["unmarked"]["items"] if x["id"] == teacher.id)
    assert rep["unmarked"]["count"] >= 1 and mine["lessons"][0]["group"] == g["name"]
    late = next(x for x in rep["overdue"]["items"] if x["id"] == owner_id)
    assert any(x["title"] == "Позвонить родителю" for x in late["tasks"])
    yesterday = (await client.get(f"/api/dashboard/day?day={today() - timedelta(days=1)}", headers=owner_h)).json()
    assert all(x["id"] != teacher.id for x in yesterday["unmarked"]["items"])

    row = next(x for x in (await client.get("/api/students?q=Пауза Причина", headers=owner_h)).json()["items"] if x["id"] == s["id"])
    assert row["months"] == 4  # 100 days: three full months and the started fourth

    await make_staff(db, "teacher", ["Янги шахар"], "+77052228802", "Учитель Курс")
    await db.commit()
    th = await login(client, "+77052228802")
    assert (await client.post("/api/training/courses", headers=th, json={"title": "Чужой курс", "role_codes": []})).status_code == 403
    assert (await client.post("/api/training/courses", headers=owner_h, json={"title": "Курс админа", "role_codes": []})).status_code == 201
    assert any(c["title"] == "Курс админа" for c in (await client.get("/api/training/courses", headers=th)).json())


async def test_return_funnel_has_no_answer_after_left_and_old_leavers_land_by_their_note(client, db, owner_h):
    """Owner, 27.11.2026: «Недозвон» right after «Ушёл»; every student who left is a card there: «Ушёл» by default,
    «Связались» when the school noted he may come back, «Договорились» when a return day is known."""
    from app.models import Lead, LeadStage, Pipeline, Student
    from app.models.learning import StudentStatus
    from app.services import retention
    from tests.conftest import branch_id
    from tests.test_core_learning import _student

    pid = await db.scalar(select(Pipeline.id).where(Pipeline.code == "return"))
    codes = list(await db.scalars(select(LeadStage.code).where(LeadStage.pipeline_id == pid).order_by(LeadStage.order)))
    assert codes[:4] == ["left", "no_answer", "contacted", "agreed"]
    bid = await branch_id(db, "Янги шахар")
    want = {}
    for i, (note, stage) in enumerate(((None, "left"), ("подумает после каникул", "contacted"), ("с 10.12.2026, вернётся", "agreed"))):
        s = await _student(db, client, owner_h, bid, f"Давно Ушёл {i}", f"+7705222770{i}")
        st = await db.get(Student, s["id"])
        st.status, st.left_at, st.return_note = StudentStatus.LEFT, now() - timedelta(days=30), note
        want[s["id"]] = stage
    await db.commit()
    out = await retention.left_to_funnel(db, commit=True)
    assert out["new"] >= 3
    for sid, stage in want.items():
        code = await db.scalar(select(LeadStage.code).join(Lead, Lead.stage_id == LeadStage.id).where(Lead.student_id == sid, Lead.pipeline_id == pid))
        assert code == stage
    assert (await retention.left_to_funnel(db, commit=True))["new"] == 0  # a second run adds nothing


async def test_no_answer_call_moves_a_return_card_to_no_answer(client, db, owner_h):
    from app.models import LeadStage, Student
    from app.models.learning import StudentStatus
    from app.services import crm, retention
    from tests.conftest import branch_id
    from tests.test_core_learning import _student

    bid = await branch_id(db, "Янги шахар")
    s = await _student(db, client, owner_h, bid, "Недозвон Ушедший", "+77052227711")
    st = await db.get(Student, s["id"])
    st.status, st.left_at = StudentStatus.LEFT, now()
    lead = await retention.return_card(db, st, None)
    await crm.got_in_touch(db, lead, None, "не берёт", answered=False)
    assert (await db.get(LeadStage, lead.stage_id)).code == "no_answer"
    await crm.got_in_touch(db, lead, None, "ответил")
    assert (await db.get(LeadStage, lead.stage_id)).code == "contacted"


async def test_return_cards_are_not_new_leads_anywhere(client, db, owner_h):
    """Owner, 28.11.2026: «Возврат» is another section: its cards stay out of the dashboard, the analytics and the reports."""
    from app.models import Student
    from app.models.learning import StudentStatus
    from app.services import retention
    from app.services.clock import today
    from tests.conftest import branch_id
    from tests.test_core_learning import _student

    bid = await branch_id(db, "Янги шахар")
    day = f"/api/dashboard/day?day={today()}"
    span = f"date_from={today()}&date_to={today()}"
    before = (await client.get(day, headers=owner_h)).json()
    a_before = (await client.get(f"/api/crm/analytics?{span}", headers=owner_h)).json()
    r_before = (await client.get(f"/api/reports/managers?{span}", headers=owner_h)).json()
    s = await _student(db, client, owner_h, bid, "Возврат Нелид", "+77052226611")
    st = await db.get(Student, s["id"])
    st.status, st.left_at = StudentStatus.LEFT, now()
    assert await retention.return_card(db, st, None) is not None
    await db.commit()
    after = (await client.get(day, headers=owner_h)).json()
    assert after["leads"]["new"]["count"] == before["leads"]["new"]["count"]
    assert after["sources"].get("return", 0) == before["sources"].get("return", 0)
    a_after = (await client.get(f"/api/crm/analytics?{span}", headers=owner_h)).json()
    assert a_after["managers"] == a_before["managers"]
    r_after = (await client.get(f"/api/reports/managers?{span}", headers=owner_h)).json()
    # owner 15.12.2026: «Вернулись» counts payments of former students only, an open return card adds nothing
    assert r_after["total"] == r_before["total"] and r_after["total"]["returned"] == 0


async def test_refusal_needs_a_reason_of_the_list_and_a_description(client, db, owner_h):
    """Owner, 28.11.2026: «Отказ» = a reason of the list + the manager's description; analytics count refusals by reason."""
    from app.services import crm as crm_svc
    from app.services.clock import today
    from tests.conftest import branch_id

    r = await client.post("/api/crm/leads", headers=owner_h, json={"full_name": "Лид Отказ Причина", "phone": "+77075559901",
                                                               "source": "walk_in", "branch_id": await branch_id(db, "Север")})
    lid = r.json()["id"]
    lost = await crm_svc.stage_by_code(db, "main", "lost")
    url = f"/api/crm/leads/{lid}/stage"
    assert (await client.post(url, headers=owner_h, json={"stage_id": lost.id, "lost_reason": "Дорого"})).status_code == 400
    assert (await client.post(url, headers=owner_h, json={"stage_id": lost.id, "lost_kind": "other", "lost_reason": "Просто так"})).status_code == 400
    assert (await client.post(f"/api/crm/leads/{lid}/lost-reason", headers=owner_h,
                              json={"lost_kind": "far", "lost_reason": "Далеко"})).status_code == 400  # not on «Отказ» yet
    r = await client.post(url, headers=owner_h, json={"stage_id": lost.id, "lost_kind": "expensive", "lost_reason": "Дорого"})
    assert r.status_code == 200 and r.json()["lost_kind"] == "expensive" and r.json()["lost_reason"] == "Дорого"
    span = f"date_from={today()}&date_to={today()}"
    kinds = {k["code"]: k["count"] for k in (await client.get(f"/api/crm/analytics?{span}", headers=owner_h)).json()["lost_kinds"]}
    r = await client.post(f"/api/crm/leads/{lid}/lost-reason", headers=owner_h, json={"lost_kind": "far", "lost_reason": "Живёт в Сайраме"})
    assert r.status_code == 200 and r.json()["lost_kind"] == "far" and r.json()["lost_reason"] == "Живёт в Сайраме"
    a = (await client.get(f"/api/crm/analytics?{span}&source=walk_in", headers=owner_h)).json()
    after = {k["code"]: k["count"] for k in a["lost_kinds"]}
    assert after["far"] == kinds["far"] + 1 and after["expensive"] == kinds["expensive"] - 1
    assert (await client.get(f"/api/crm/analytics?{span}&source=no_such", headers=owner_h)).json()["total"]["new"] == 0
    card = (await client.get(f"/api/crm/leads/{lid}", headers=owner_h)).json()
    assert any("Причина отказа: Далеко. Живёт в Сайраме" in (e["text"] or "") for e in card["events"])


async def test_dashboard_crm_funnel_and_conversion_without_unqualified(client, db, owner_h):
    """Owner, 28.11.2026: dashboard CRM row with refusals, stuck leads and a conversion that ignores unqualified refusals."""
    from datetime import timedelta

    from app.models import Lead
    from app.services import crm as crm_svc
    from app.services.clock import now, today
    from tests.conftest import branch_id

    bid = await branch_id(db, "Север")
    day = f"/api/dashboard/day?day={today()}"
    before = (await client.get(day, headers=owner_h)).json()
    ids = []
    for i in range(3):
        r = await client.post("/api/crm/leads", headers=owner_h, json={"full_name": f"Лид Конверсия {i}", "phone": f"+7707555880{i}",
                                                                   "source": "walk_in", "branch_id": bid})
        ids.append(r.json()["id"])
    lost = await crm_svc.stage_by_code(db, "main", "lost")
    for lid, kind in ((ids[0], "far"), (ids[1], "expensive")):
        r = await client.post(f"/api/crm/leads/{lid}/stage", headers=owner_h, json={"stage_id": lost.id, "lost_kind": kind, "lost_reason": "Причина"})
        assert r.status_code == 200
    stuck = await db.get(Lead, ids[2])
    stuck.created_at = now() - timedelta(hours=30)
    await db.commit()
    after = (await client.get(day, headers=owner_h)).json()
    assert after["leads"]["lost"]["count"] == before["leads"]["lost"]["count"] + 2
    assert after["leads"]["stale"]["count"] == before["leads"]["stale"]["count"]  # a day shows only its own leads
    assert "trial_done" in after["leads"]
    c0, c1 = before["conversion"], after["conversion"]
    assert c1["unqualified"]["count"] == c0["unqualified"]["count"] + 1
    assert c1["base"] == c0["base"] + 1  # «Другое» stays in the base, «далеко» leaves it, the stuck one is yesterday's
    far = next(x for x in c1["unqualified"]["items"] if x["id"] == ids[0])
    assert far["lost_kind"] == "far" and any(x["id"] == ids[1] and x["lost_kind"] == "expensive" for x in c1["qualified"]["items"])
    assert c1["percent"] == round(100 * c1["paid"] / c1["base"], 1)


async def test_first_absence_is_the_teachers_task_and_done_needs_a_result(db, client, owner_h):
    """Owner, 28.11.2026: the first absence without a reason → a task for the lesson's teacher; a task is closed only
    with the result written; the list is filtered by kind; a student may join a group from a future day."""
    from datetime import timedelta

    from app.models import GroupMember, Task, TaskAssignee
    from app.services.clock import today
    from tests.test_nov14 import _methodist, _past_lesson, _setup, _student

    bid, teacher, room, g = await _setup(db, client, owner_h)
    await _methodist(db)
    s = await _student(db, client, owner_h, bid)
    # a future «в группе с»: fine up to two months ahead
    far = (today() + timedelta(days=90)).isoformat()
    assert (await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"], "joined_on": far})).status_code == 400
    week = today() + timedelta(days=7)
    r = await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"], "joined_on": week.isoformat()})
    assert r.status_code == 201, r.text
    m = await db.scalar(select(GroupMember).where(GroupMember.student_id == s["id"]))
    assert m.joined_on == week
    l0 = await _past_lesson(db, g, teacher, room, 0)
    sheet = (await client.get(f"/api/lessons/{l0.id}", headers=owner_h)).json()
    assert s["id"] not in [x.get("student_id") for x in sheet.get("students", sheet.get("marks", []))]
    m.joined_on = today() - timedelta(days=10)
    await db.commit()

    l1 = await _past_lesson(db, g, teacher, room, 3)
    l2 = await _past_lesson(db, g, teacher, room, 1)
    mark = lambda lesson: client.put(f"/api/lessons/{lesson.id}/attendance", headers=owner_h,  # noqa: E731
                                     json={"topic": "Тема урока", "marks": [{"student_id": s["id"], "status": "absent"}], "reason": "отметка"})
    assert (await mark(l1)).status_code == 200
    first = list(await db.scalars(select(Task).where(Task.auto_kind == "absence1", Task.link_id == s["id"])))
    assert len(first) == 1 and "Узнать причину пропуска" in first[0].title
    assert list(await db.scalars(select(TaskAssignee.user_id).where(TaskAssignee.task_id == first[0].id))) == [teacher.id]
    assert (await mark(l2)).status_code == 200  # the second in a row: methodist's task, no new one for the teacher
    assert len(list(await db.scalars(select(Task).where(Task.auto_kind == "absence1", Task.link_id == s["id"])))) == 1
    assert len(list(await db.scalars(select(Task).where(Task.auto_kind == "absence2", Task.link_id == s["id"])))) == 1

    tid = first[0].id
    assert (await client.patch(f"/api/tasks/{tid}", headers=owner_h, json={"status": "done"})).status_code == 400
    assert (await client.patch(f"/api/tasks/{tid}", headers=owner_h, json={"status": "done", "result": "  "})).status_code == 400
    r = await client.patch(f"/api/tasks/{tid}", headers=owner_h, json={"status": "done", "result": "Болел"})
    assert r.status_code == 200 and r.json()["status"] == "done" and r.json()["kind"] == "absence"
    # owner 15.12.2026: the reason shows on the red day of the card's calendar
    from app.services.clock import local as _local
    month = (await client.get(f"/api/students/{s['id']}/attendance-month?month={_local(l1.starts_at):%Y-%m}", headers=owner_h)).json()
    assert next(x for x in month["marks"] if x["lesson_id"] == l1.id)["reason"] == "Болел"
    assert any(c["text"] == "Результат: Болел" for c in (await client.get(f"/api/tasks/{tid}/comments", headers=owner_h)).json())
    other = (await client.post("/api/tasks", headers=owner_h, json={"title": "Обычная задача", "assignee_ids": [teacher.id]})).json()
    ids = lambda kind: [x["id"] for x in (client_json[kind])["items"]]  # noqa: E731
    client_json = {k: (await client.get(f"/api/tasks?box=all&kind={k}&limit=200", headers=owner_h)).json() for k in ("absence", "other", "leave")}
    assert tid in ids("absence") and other["id"] not in ids("absence")
    assert other["id"] in ids("other") and tid not in ids("other") and tid not in ids("leave")


async def test_ads_statistics_are_read_from_meta_and_joined_with_crm(client, db, owner_h, monkeypatch):
    """Owner, 28.11.2026: Facebook ads numbers (spend, clicks) next to the CRM leads; read only, by day and campaign."""
    from app.models import AdInsight
    from app.services import meta
    from app.services.clock import today
    from tests.conftest import branch_id

    r = (await client.get("/api/ads/report", headers=owner_h)).json()
    assert r["configured"] is False and r["total"]["spend"] == 0 and r["campaigns"] == []
    assert (await client.post("/api/ads/sync", headers=owner_h)).status_code == 400
    calls = []

    async def fake(since, until, by_age=False, by_ad=False):
        if by_age or by_ad:
            return []
        calls.append((since, until))
        return [{"date_start": today().isoformat(), "campaign_id": "111", "campaign_name": "Kids", "account_currency": "USD",
                 "spend": "12.50", "impressions": "1000", "reach": "800", "clicks": "50", "inline_link_clicks": "40",
                 "actions": [{"action_type": "lead", "value": "3"}, {"action_type": "onsite_conversion.messaging_conversation_started_7d", "value": "2"},
                             {"action_type": "link_click", "value": "40"}]},
                {"date_start": today().isoformat(), "campaign_id": "222", "campaign_name": "IELTS", "spend": "7.5", "impressions": "500", "clicks": "10"},
                {"date_start": "bad", "campaign_id": "333"}]

    monkeypatch.setattr(meta, "ads_ready", lambda: True)
    monkeypatch.setattr(meta, "ads_insights", fake)
    for _ in range(2):  # a second reading updates the same rows
        r = await client.post("/api/ads/sync", headers=owner_h)
        assert r.status_code == 200 and r.json()["rows"] == 2, r.text
    assert len(list(await db.scalars(select(AdInsight)))) == 2
    await client.post("/api/crm/leads", headers=owner_h, json={"full_name": "Лид Реклама", "phone": "+77075557701", "source": "instagram",
                                                              "branch_id": await branch_id(db, "Север")})
    r = (await client.get(f"/api/ads/report?date_from={today()}&date_to={today()}", headers=owner_h)).json()
    assert r["configured"] and r["currency"] == "USD"
    assert r["total"] == {"spend": 20.0, "impressions": 1500, "reach": 800, "clicks": 60, "link_clicks": 40, "results": 5, "ctr": 4.0, "cpc": 0.33}
    assert [c["name"] for c in r["campaigns"]] == ["Kids", "IELTS"] and len(r["days"]) == 1
    assert r["crm"]["leads"] >= 1 and r["crm"]["cost_per_lead"] == round(20.0 / r["crm"]["leads"], 2)

    async def refused(since, until, by_age=False, by_ad=False):
        raise RuntimeError("(#200) Ad account owner has NOT grant ads_read permission")

    monkeypatch.setattr(meta, "ads_insights", refused)
    r = await client.post("/api/ads/sync", headers=owner_h)
    assert r.status_code == 400 and "ads_read" in r.json()["detail"]


async def test_binotel_incoming_calls_become_leads_without_doubles(client, db, owner_h, monkeypatch):
    """Owner, 28.11.2026: a call from an unknown number → a lead; from a known lead → its history; from a student → no lead."""
    from app.models import Lead, LeadEvent, PhoneCall
    from app.services import binotel
    from app.services.clock import now
    from tests.conftest import branch_id
    from tests.test_core_learning import _student

    assert (await binotel.sync(db))["ok"] is False  # no keys: nothing is asked
    bid = await branch_id(db, "Север")
    await _student(db, client, owner_h, bid, "Ученик Звонит", "+77051119901")
    old = (await client.post("/api/crm/leads", headers=owner_h, json={"full_name": "Лид Звонит", "phone": "+77051119902",
                                                                    "source": "walk_in", "branch_id": bid})).json()
    ts = int(now().timestamp()) - 120
    rows = {
        "1": {"generalCallID": "1", "startTime": str(ts), "callType": "0", "externalNumber": "87051119900", "internalNumber": "901",
              "disposition": "ANSWER", "waitsec": "5", "billsec": "135", "employeeData": {"name": "Айгерим"}, "pbxNumberData": {"number": "0725300000"}},
        "2": {"generalCallID": "2", "startTime": str(ts + 10), "callType": "0", "externalNumber": "7051119902", "disposition": "NOANSWER", "billsec": "0"},
        "3": {"generalCallID": "3", "startTime": str(ts + 20), "callType": "0", "externalNumber": "+7 705 111 99 01", "disposition": "ANSWER", "billsec": "30"},
        "4": {"generalCallID": "4", "startTime": str(ts + 30), "callType": "0", "externalNumber": "87051119900", "disposition": "ONLINE"},
        "6": {"generalCallID": "6", "startTime": str(ts + 50), "callType": "0", "externalNumber": "87051119900", "disposition": "CANCEL"},
    }
    asked = []

    async def fake(since):
        asked.append(since)
        return list(rows.values())

    monkeypatch.setattr(binotel, "ready", lambda: True)
    out_rows: dict = {}

    async def fake_out(since):
        return list(out_rows.values())

    monkeypatch.setattr(binotel, "incoming_since", fake)
    monkeypatch.setattr(binotel, "outgoing_since", fake_out)
    monkeypatch.setattr(binotel, "PAUSE", 0)
    n_leads = len(list(await db.scalars(select(Lead))))
    out = await binotel.sync(db)
    assert out == {"ok": True, "read": 5, "taken": 4, "leads": 1}
    assert (await binotel.sync(db))["taken"] == 0  # the same calls again: nothing twice
    assert len(list(await db.scalars(select(Lead)))) == n_leads + 1
    new = await db.scalar(select(Lead).where(Lead.phone == "+77051119900"))
    assert new.source == "call" and new.branch_id is None and new.full_name == "Звонок +77051119900"
    texts = [e.text for e in await db.scalars(select(LeadEvent).where(LeadEvent.lead_id == new.id).order_by(LeadEvent.id))]
    assert "Входящий звонок: разговор 2:15, принял(а) Сымбат" in texts and texts.count("Пропущенный звонок") == 1
    missed = await db.scalar(select(LeadEvent).where(LeadEvent.lead_id == old["id"], LeadEvent.text == "Пропущенный звонок"))
    assert missed is not None and missed.kind == "note" and "result" not in missed.meta
    calls = {c.external_id: c for c in await db.scalars(select(PhoneCall))}
    assert set(calls) == {"1", "2", "3", "6"} and calls["3"].student_id is not None and calls["3"].lead_id is None
    assert calls["2"].lead_id == old["id"] and calls["1"].answered and not calls["6"].answered
    # a missed call → one «Перезвонить» task for the managers, however many times the client rang
    from app.models import Task, TaskAssignee
    tasks = list(await db.scalars(select(Task).where(Task.auto_kind == "callback")))
    assert {t.link_id for t in tasks} == {new.id, old["id"]} and len(tasks) == 2 and all(t.link_type == "lead" for t in tasks)
    mine = next(t for t in tasks if t.link_id == new.id)
    assert mine.title == "Перезвонить: Звонок +77051119900" and mine.status == "new"
    assert await db.scalar(select(TaskAssignee.id).where(TaskAssignee.task_id == mine.id))
    # the manager writes that he called back: the task of that lead is closed by itself
    mine_old = next(t for t in tasks if t.link_id == old["id"])
    for result, status in (("no_answer", "new"), ("thinking", "done")):
        r = await client.post(f"/api/crm/leads/{old['id']}/events", headers=owner_h, json={"kind": "call", "text": "Перезвонил", "result": result})
        assert r.status_code == 201, r.text
        await db.refresh(mine_old)
        assert mine_old.status == status
    rows["4"]["disposition"], rows["4"]["billsec"] = "ANSWER", "60"  # the call that was going on is over now
    assert (await binotel.sync(db))["taken"] == 1 and asked[-1] <= ts
    await db.refresh(mine)
    assert mine.status == "done"  # the client rang again and got through
    srcs = {x["code"]: x for x in (await client.get("/api/crm/sources", headers=owner_h)).json()}
    assert srcs["call"]["name"] == "Звонок (Binotel)" and srcs["call"]["system"]
    # owner, 30.11.2026: every incoming call is listed on the site, answered or missed
    lst = (await client.get("/api/crm/calls", headers=owner_h)).json()
    # of the two missed calls the manager wrote down a call to one client; nobody reached the other after his last ring
    assert lst["stats"] == {"all": 5, "answered": 3, "missed": 2, "waiting": 1, "outgoing": 0} and lst["total"] == 5 and len(lst["items"]) == 5
    assert {x["lead"]["id"]: x["called_back"] for x in lst["items"] if not x["answered"]} == {old["id"]: True, new.id: False}
    assert lst["items"][-1]["status"] == "answered" and lst["items"][-1]["called_back"] is None
    rows["7"] = {"generalCallID": "7", "startTime": str(ts + 70), "callType": "0", "externalNumber": "87051119977", "disposition": "BUSY"}
    rows["8"] = {"generalCallID": "8", "startTime": str(ts + 80), "callType": "0", "externalNumber": "87051119978", "disposition": "CALLING"}
    assert (await binotel.sync(db))["taken"] == 1  # the one still ringing waits for its final state
    wait = (await client.get("/api/crm/calls?kind=waiting", headers=owner_h)).json()
    assert wait["stats"]["waiting"] == 2 and wait["total"] == 2 and wait["items"][0]["status"] == "busy" and wait["items"][0]["called_back"] is False
    del rows["7"], rows["8"]
    await db.execute(delete(PhoneCall).where(PhoneCall.external_id == "7"))
    await db.commit()
    lst = (await client.get("/api/crm/calls", headers=owner_h)).json()
    del lst["stats"]["waiting"]
    first = lst["items"][-1]
    assert first["phone"] == "+77051119900" and first["answered"] and first["billsec"] == 135 and first["employee"] == "Сымбат"
    assert first["lead"] == {"id": new.id, "name": "Звонок +77051119900"} and first["student"] is None and first["line"] == "0725300000"
    assert next(x for x in lst["items"] if x["student"])["student"]["name"] == "Ученик Звонит"
    missed_only = (await client.get("/api/crm/calls?kind=missed&q=8 705 111 99 02", headers=owner_h)).json()
    assert missed_only["total"] == 1 and missed_only["items"][0]["lead"]["id"] == old["id"] and missed_only["stats"]["all"] == 1
    far = (await client.get("/api/crm/calls?date_from=2020-01-01&date_to=2020-01-31", headers=owner_h)).json()
    assert far["total"] == 0 and far["stats"]["all"] == 0
    # outgoing calls (owner, 30.11.2026): listed, written into the lead's history, never a new lead
    n_leads = len(list(await db.scalars(select(Lead))))
    out_rows.update({
        "o1": {"generalCallID": "o1", "startTime": str(ts + 100), "externalNumber": "87051119900", "internalNumber": "901", "disposition": "ANSWER",
               "billsec": "61", "employeeData": {"name": "Айгерим"}},
        "o2": {"generalCallID": "o2", "startTime": str(ts + 110), "externalNumber": "87051119902", "disposition": "NOANSWER", "billsec": "0"},
        "o3": {"generalCallID": "o3", "startTime": str(ts + 120), "externalNumber": "87770001122", "disposition": "ANSWER", "billsec": "20"},
        "o4": {"generalCallID": "o4", "startTime": str(ts + 130), "externalNumber": "87051119901", "disposition": "ANSWER", "billsec": "15"},
    })
    assert (await binotel.sync(db))["taken"] == 4 and (await binotel.sync(db))["taken"] == 0
    assert len(list(await db.scalars(select(Lead)))) == n_leads
    texts = [e.text for e in await db.scalars(select(LeadEvent).where(LeadEvent.lead_id == new.id).order_by(LeadEvent.id))]
    assert texts[-1] == "Исходящий звонок: разговор 1:01, звонил(а) Сымбат"
    texts = [e.text for e in await db.scalars(select(LeadEvent).where(LeadEvent.lead_id == old["id"]).order_by(LeadEvent.id))]
    assert texts[-1] == "Исходящий звонок: не дозвонились"
    lst = (await client.get("/api/crm/calls", headers=owner_h)).json()
    # the school reached the client whose last ring was missed: nobody is waiting for a call back now
    assert lst["stats"] == {"all": 9, "answered": 3, "missed": 2, "waiting": 0, "outgoing": 4}
    outs = (await client.get("/api/crm/calls?kind=outgoing", headers=owner_h)).json()["items"]
    assert [(x["status"], bool(x["lead"]), bool(x["student"])) for x in outs] == [
        ("out", False, True), ("out", False, False), ("out_missed", True, False), ("out", True, False)]
    assert all(x["incoming"] is False and x["called_back"] is None for x in outs)
    # owner, 30.11.2026: the site shows the employee's own name for an internal number or a telephony name
    assert {x["employee"] for x in outs} == {"Сымбат", None}  # 901 «Айгерим» in the telephony is Сымбат on the site
    r = await client.put("/api/settings/phone_names", headers=owner_h, json={"value": "901 = Камила; айгерим=Ару"})
    assert r.status_code == 204, r.text
    lst = (await client.get("/api/crm/calls", headers=owner_h)).json()["items"]
    assert {x["employee"] for x in lst if x["internal"] == "901"} == {"Камила"}

    async def refused(since):
        raise RuntimeError("No such method")

    monkeypatch.setattr(binotel, "outgoing_since", refused)
    assert (await binotel.sync(db))["ok"] is True  # incoming calls go on even if the outgoing list is refused


async def test_trial_visitor_brings_the_teacher_nothing_and_duo_pays_2000_with_recalc(client, db, owner_h):
    """Owner, 30.11.2026: no teacher pay for trial lessons or trial visitors, duo lesson 2000; lessons since 01.11 are counted again."""
    from app.models import Accrual, Lesson, RateSetting
    from app.services.payroll import TRIAL_UNPAID_FROM, recalc_trial_duo
    from app.services.values import rate
    from tests.conftest import branch_id

    assert await rate(db, "teacher_duo_lesson", TRIAL_UNPAID_FROM) == 2000
    bid = await branch_id(db, "Янги шахар")
    teacher = await make_staff(db, "teacher", ["Янги шахар"], "+77052228100", "Пробный Учитель")
    from app.models import Room
    room = await db.scalar(select(Room).where(Room.branch_id == bid).order_by(Room.id))
    from tests.test_core_learning import _lesson_now, _student
    from tests.conftest import level_id
    g = (await client.post("/api/groups", headers=owner_h, json={"name": "Дуэт П", "branch_id": bid, "level_id": await level_id(db, "ELE"),
                                                                "teacher_id": teacher.id, "room_id": room.id, "kind": "duo"})).json()
    s = await _student(db, client, owner_h, bid, "Дуэт Ученик", "+77052228101")
    await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"]})
    lesson = await _lesson_now(db, g, teacher, room)
    r = await client.put(f"/api/lessons/{lesson.id}/attendance", headers=owner_h, json={"topic": "Тема урока", "marks": [{"student_id": s["id"], "status": "present"}], "reason": "позже"})
    assert r.status_code == 200, r.text
    a = await db.scalar(select(Accrual).where(Accrual.kind == "lesson", Accrual.ref_id == lesson.id))
    assert a.amount == 2000
    # counted the old way: 2500 by a rate row of November
    db.add(RateSetting(key="teacher_duo_lesson", value=2500, effective_from=TRIAL_UNPAID_FROM))
    a.amount = 2500
    await db.commit()
    pre = await recalc_trial_duo(db, False)
    await db.refresh(a)
    assert pre["changed"] == 1 and pre["diff"] == -500 and a.amount == 2500 and await rate(db, "teacher_duo_lesson", TRIAL_UNPAID_FROM) == 2500
    assert (await recalc_trial_duo(db, True))["diff"] == -500
    await db.refresh(a)
    assert a.amount == 2000 and await rate(db, "teacher_duo_lesson", TRIAL_UNPAID_FROM) == 2000
    # a trial lesson: nothing for the teacher
    les = await db.get(Lesson, lesson.id)
    les.is_trial = True
    await db.commit()
    assert (await recalc_trial_duo(db, True))["diff"] == -2000
    await db.refresh(a)
    assert a.amount == 0 and "пробный урок" in a.description


async def test_admin_corrects_lesson_pay_with_reason_and_second_miss_in_a_row_is_unpaid(client, db, owner_h):
    """Owner, 30.11.2026: «Исправить» for administrators only, a reason is a must, history is kept; the first miss
    without a reason pays half, the next one running pays nothing."""
    from datetime import timedelta

    from app.models import Accrual, Lesson, Room
    from tests.conftest import branch_id, level_id
    from tests.test_core_learning import _lesson_now, _student

    bid = await branch_id(db, "Янги шахар")
    teacher = await make_staff(db, "teacher", ["Янги шахар"], "+77052228200", "Исправить Учитель")
    th = await login(client, "+77052228200")
    room = await db.scalar(select(Room).where(Room.branch_id == bid).order_by(Room.id))
    g = (await client.post("/api/groups", headers=owner_h, json={"name": "Индив Подряд", "branch_id": bid, "level_id": await level_id(db, "ELE"),
                                                                "teacher_id": teacher.id, "room_id": room.id, "kind": "individual"})).json()
    s = await _student(db, client, owner_h, bid, "Подряд Пропуск", "+77052228201")
    await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"]})
    from app.models import GroupMember
    from app.services.clock import today
    for m in await db.scalars(select(GroupMember).where(GroupMember.student_id == s["id"])):
        m.joined_on = today() - timedelta(days=30)
    third = await _lesson_now(db, g, teacher, room)
    ids = []
    for days in (4, 2):
        l = Lesson(branch_id=bid, group_id=g["id"], level_id=g["level_id"], teacher_id=teacher.id, room_id=room.id,
                   starts_at=third.starts_at - timedelta(days=days), ends_at=third.ends_at - timedelta(days=days))
        db.add(l)
        await db.flush()
        ids.append(l.id)
    await db.commit()
    ids.append(third.id)

    async def mark(lid, status):
        r = await client.put(f"/api/lessons/{lid}/attendance", headers=owner_h, json={"topic": "Тема урока", "marks": [{"student_id": s["id"], "status": status}], "reason": "позже"})
        assert r.status_code == 200, r.text
        return r.json()

    async def paid(lid):
        a = await db.scalar(select(Accrual).where(Accrual.kind == "lesson", Accrual.ref_id == lid))
        await db.refresh(a)
        return a.amount

    for lid in ids:
        ro = await mark(lid, "absent")
    assert [await paid(x) for x in ids] == [1000, 0, 0]
    assert ro["pay"]["amount"] == 0 and "повторно" in ro["pay"]["description"]
    await mark(ids[1], "present")  # he came to the second one: the third is a first miss again
    assert [await paid(x) for x in ids] == [1000, 2000, 1000]
    # the teacher sees no pay block and cannot correct; a reason is a must
    assert (await client.get(f"/api/lessons/{ids[2]}/attendance", headers=th)).json()["pay"] is None
    assert (await client.put(f"/api/lessons/{ids[2]}/pay", headers=th, json={"amount": 0, "reason": "так надо"})).status_code == 403
    assert (await client.put(f"/api/lessons/{ids[2]}/pay", headers=owner_h, json={"amount": 0})).status_code == 422
    r = await client.put(f"/api/lessons/{ids[2]}/pay", headers=owner_h, json={"amount": 0, "reason": "ученик не ходит третий раз"})
    assert r.status_code == 200, r.text
    pay = r.json()
    assert pay["amount"] == 0 and pay["fixed"] is True and pay["history"][0]["kind"] == "pay"
    assert pay["history"][0]["before"] == 1000 and pay["history"][0]["after"] == 0 and pay["history"][0]["reason"] == "ученик не ходит третий раз"
    await mark(ids[2], "absent")  # marking again does not bring the automatic sum back
    assert await paid(ids[2]) == 0
    r = await client.put(f"/api/lessons/{ids[2]}/pay", headers=owner_h, json={"amount": None, "reason": "вернуть расчёт"})
    assert r.json()["amount"] == 1000 and r.json()["fixed"] is False and len([h for h in r.json()["history"] if h["kind"] == "pay"]) == 2


async def test_second_lesson_at_the_same_time_pays_the_rate_only_and_group_keeping_bonus(client, db, owner_h, monkeypatch):
    """Owner, 01.12.2026: a teacher with two lessons at once gets no per-student extra for the second (the substitution);
    a group that kept 12 students through the month brings its teacher 1000 a held lesson, 10–11 → 500."""
    from datetime import timedelta

    from app.models import Accrual, GroupMember, Lesson, Room
    from app.services import group_bonus
    from app.services.clock import period_of, today
    from app.services.payroll import recalc_at_once
    from tests.conftest import branch_id, level_id
    from tests.test_core_learning import _lesson_now, _student

    bid = await branch_id(db, "Янги шахар")
    t1 = await make_staff(db, "teacher", ["Янги шахар"], "+77052228300", "Свой Урок")
    t2 = await make_staff(db, "teacher", ["Янги шахар"], "+77052228301", "Чужой Урок")
    rooms = list(await db.scalars(select(Room).where(Room.branch_id == bid).order_by(Room.id)))
    lessons, groups = [], []
    for i, (t, n) in enumerate(((t1, 12), (t2, 10))):
        g = (await client.post("/api/groups", headers=owner_h, json={"name": f"Вместе {i}", "branch_id": bid, "level_id": await level_id(db, "ELE"),
                                                                    "teacher_id": t.id, "room_id": rooms[i].id, "capacity": 15})).json()
        sids = []
        for k in range(n):
            s = await _student(db, client, owner_h, bid, f"Вместе Ученик {i}{k:02d}", f"+770599{i}{k:02d}00")
            r = await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"]})
            assert r.status_code in (200, 201), r.text
            sids.append(s["id"])
        for m in await db.scalars(select(GroupMember).where(GroupMember.group_id == g["id"])):
            m.joined_on = today().replace(day=1) - timedelta(days=40)
        await db.commit()
        lesson = await _lesson_now(db, g, t, rooms[i])
        lessons.append((lesson, sids))
        groups.append(g)

    async def mark(lesson, sids):
        r = await client.put(f"/api/lessons/{lesson.id}/attendance", headers=owner_h,
                             json={"topic": "Тема урока", "marks": [{"student_id": x, "status": "present"} for x in sids], "reason": "позже"})
        assert r.status_code == 200, r.text

    async def paid(lesson):
        a = await db.scalar(select(Accrual).where(Accrual.kind == "lesson", Accrual.ref_id == (lesson if isinstance(lesson, int) else lesson.id)))
        await db.refresh(a)
        return a

    for lesson, sids in lessons:
        await mark(lesson, sids)
    assert [(await paid(x)).amount for x, _ in lessons] == [2500 + 700, 2500 + 500]
    # the first teacher takes the second group's lesson too: for that one the rate only
    other = lessons[1][0]
    other.actual_teacher_id = t1.id
    await db.commit()
    t1_id, first_id, other_lesson, other = t1.id, lessons[0][0].id, other, other.id
    pre = await recalc_at_once(db, False)
    assert pre["changed"] == 1 and pre["diff"] == -500 and (await paid(other)).amount == 3000
    assert (await recalc_at_once(db, True))["diff"] == -500
    a = await paid(other)
    assert a.amount == 2500 and a.user_id == t1_id and "без доплаты" in a.description
    assert (await paid(first_id)).amount == 3200
    await db.refresh(other_lesson)
    await mark(other_lesson, lessons[1][1])  # marking again keeps it
    assert (await paid(other)).amount == 2500

    # the bonus of the month: both groups kept their students
    period = period_of(today())
    out = await group_bonus.run(db, period, False)
    mine = {x.split(" (")[0]: x for x in out["lines"] if x.startswith("Вместе")}
    assert "12 -> 12 уч., 1 ур. x 1000 = 1000" in mine["Вместе 0"] and "10 -> 10 уч., 1 ур. x 500 = 500" in mine["Вместе 1"]
    assert not await db.scalar(select(Accrual.id).where(Accrual.kind == "group_keep"))
    # one student leaves the second group before the end of the month: no bonus for it
    m = await db.scalar(select(GroupMember).where(GroupMember.group_id == groups[1]["id"]).limit(1))
    m.left_on = today().replace(day=1) + timedelta(days=1)
    await db.commit()
    out = await group_bonus.run(db, period, True)
    assert [x for x in out["lines"] if x.startswith("Вместе")] == [mine["Вместе 0"]] and out["new"] >= 1
    b = await db.scalar(select(Accrual).where(Accrual.kind == "group_keep", Accrual.ref_id == groups[0]["id"]))
    assert b.amount == 1000 and b.user_id == t1_id and b.period == period and "Бонус за сохранение группы" in b.description
    assert (await group_bonus.run(db, period, True))["new"] == 0  # once a month
    page = (await client.get(f"/api/payroll/person?user_id={t1_id}&period={period}", headers=owner_h)).json()
    sec = next(x for x in page["groups"] if x["group_id"] == groups[0]["id"])
    assert sec["bonus"] == 1000 and sec["bonus_note"].startswith("12 уч. в начале")  # shown next to its group
    assert (sec["base"], sec["kpi"]) == (2500, 700)
    # a fixed course sum on a lesson that no longer shows its course is not «KPI» (group 236-В on prod, 01.12.2026)
    acc = await paid(first_id)
    acc.amount, acc.description = 5000, "Урок Вместе 0: 12 уч. · IELTS 5000"
    await db.commit()
    page = (await client.get(f"/api/payroll/person?user_id={t1_id}&period={period}", headers=owner_h)).json()
    sec = next(x for x in page["groups"] if x["group_id"] == groups[0]["id"])
    assert (sec["base"], sec["kpi"]) == (5000, 0)
    monkeypatch.setattr(group_bonus, "today", lambda: today().replace(day=2))
    assert await group_bonus.monthly(db) is None  # only on the 1st


async def test_group_finished_by_mistake_comes_back_with_lessons_and_students(client, db, owner_h):
    """Owner, 02.12.2026 (group 537-S): the reverse of «Завершить группу»."""
    from datetime import timedelta

    from app.models import Group, GroupMember, Lesson, Room
    from app.services import group_restore
    from app.services.clock import now
    from tests.conftest import branch_id, level_id
    from tests.test_core_learning import _student

    bid = await branch_id(db, "Янги шахар")
    teacher = await make_staff(db, "teacher", ["Янги шахар"], "+77052228400", "Вернуть Группу")
    room = await db.scalar(select(Room).where(Room.branch_id == bid).order_by(Room.id.desc()))
    g = (await client.post("/api/groups", headers=owner_h, json={"name": "537-T", "branch_id": bid, "level_id": await level_id(db, "ELE"),
                                                                "teacher_id": teacher.id, "room_id": room.id})).json()
    sids = []
    for k in range(2):
        s = await _student(db, client, owner_h, bid, f"Вернуть Ученик {k}", f"+7705996{k}5500")
        await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": s["id"]})
        sids.append(s["id"])
    for d in (1, 2, 3):
        db.add(Lesson(branch_id=bid, group_id=g["id"], level_id=g["level_id"], teacher_id=teacher.id, room_id=room.id,
                      starts_at=now() + timedelta(days=d), ends_at=now() + timedelta(days=d, hours=1)))
    await db.commit()
    gid, room_id, teacher_id = g["id"], room.id, teacher.id
    assert (await client.post(f"/api/groups/{gid}/archive", headers=owner_h)).status_code == 204
    assert (await group_restore.restore(db, gid, False))["lessons"] == 3
    grp = await db.get(Group, gid)
    await db.refresh(grp)
    assert grp.archived_at is not None  # preview changed nothing
    # meanwhile one student joined another group and the room got taken for one of the days
    g2 = (await client.post("/api/groups", headers=owner_h, json={"name": "538-T", "branch_id": bid, "level_id": grp.level_id,
                                                                 "teacher_id": teacher_id, "room_id": room_id})).json()
    await client.post(f"/api/groups/{g2['id']}/members", headers=owner_h, json={"student_id": sids[1]})
    db.add(Lesson(branch_id=bid, group_id=g2["id"], level_id=grp.level_id, teacher_id=teacher_id, room_id=room_id,
                  starts_at=now() + timedelta(days=2), ends_at=now() + timedelta(days=2, hours=1)))
    await db.commit()
    out = await group_restore.by_name(db, "537-t", True)
    assert out["ok"] and out["lessons"] == 2 and len(out["lessons_skipped"]) == 1
    assert out["members"] == ["Вернуть Ученик 0"] and "538-T" in out["members_skipped"][0]
    await db.refresh(grp)
    assert grp.archived_at is None and grp.status == "active"
    open_members = set(await db.scalars(select(GroupMember.student_id).where(GroupMember.group_id == gid, GroupMember.left_on.is_(None))))
    assert open_members == {sids[0]}
    assert (await group_restore.restore(db, gid, True))["ok"] is False  # not in the archive any more
    # the same from the group's page, for administrators; and the action log tells it in plain words
    assert (await client.post(f"/api/groups/{gid}/archive", headers=owner_h)).status_code == 204
    assert (await client.get(f"/api/groups/{gid}", headers=owner_h)).json()["status"] == "finished"
    pre = (await client.post(f"/api/groups/{gid}/restore?preview=true", headers=owner_h)).json()
    assert pre["members"] == ["Вернуть Ученик 0"] and pre["lessons"] == 2
    assert (await client.post(f"/api/groups/{gid}/restore", headers=owner_h)).status_code == 200
    log = (await client.get(f"/api/audit?entity=group&entity_id={gid}&important=true&hide_logins=true", headers=owner_h)).json()["items"]
    assert [x["action"] for x in log[:2]] == ["group.restore", "group.archive"] and all(x["important"] and x["subject"] == "537-T" for x in log)
    closed = log[1]
    assert closed["title"] == "Группа завершена (закрыта)" and closed["link"] == f"/groups/{gid}"
    got = {c["key"]: c["after"] for c in closed["changes"]}
    assert got["Уроков отменено"] == "2" and got["Ученики"] == "Вернуть Ученик 0" and got["Учеников выведено"] == "1"
    upd = await client.patch(f"/api/groups/{gid}", headers=owner_h, json={"name": "537-T", "level_id": await level_id(db, "PRE"), "teacher_id": teacher_id,
                                                                         "room_id": room_id, "capacity": 12, "status": "active", "kind": "group"})
    if upd.status_code == 200:
        row = (await client.get(f"/api/audit?entity=group&entity_id={gid}", headers=owner_h)).json()["items"][0]
        lvl = next(c for c in row["changes"] if c["key"] == "Уровень")
        assert lvl["before"] and not lvl["before"].isdigit() and lvl["after"] != lvl["before"]
