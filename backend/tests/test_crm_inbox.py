import hashlib
import hmac
import json
from datetime import timedelta

from sqlalchemy import func, select

from app.core.config import get_settings
from app.models import Accrual, Conversation, ExternalContact, Lead, LeadStage, Lesson, Question, Room, Test
from app.services.clock import now
from tests.conftest import branch_id, level_id, login, make_staff

YANGI = "Янги шахар"


def signed(payload: dict) -> tuple[bytes, dict]:
    body = json.dumps(payload).encode()
    sig = hmac.new(get_settings().meta_app_secret.encode(), body, hashlib.sha256).hexdigest()
    return body, {"X-Hub-Signature-256": f"sha256={sig}", "Content-Type": "application/json"}


def wa_payload(wa_id: str, mid: str, text: str, name: str = "Асель") -> dict:
    return {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {
        "contacts": [{"wa_id": wa_id, "profile": {"name": name}}],
        "messages": [{"from": wa_id, "id": mid, "timestamp": str(int(now().timestamp())), "type": "text", "text": {"body": text}}],
    }}]}]}


def ig_payload(sender: str, mid: str, text: str) -> dict:
    return {"object": "instagram", "entry": [{"messaging": [{"sender": {"id": sender}, "timestamp": int(now().timestamp() * 1000),
                                                             "message": {"mid": mid, "text": text}}]}]}


async def test_webhook_rejects_bad_signature(client, db):
    r = await client.post("/api/webhooks/meta", content=json.dumps(wa_payload("77011112233", "m1", "hi")),
                          headers={"X-Hub-Signature-256": "sha256=deadbeef", "Content-Type": "application/json"})
    assert r.status_code == 401
    assert await db.scalar(select(func.count()).select_from(Lead)) == 0


async def test_whatsapp_message_creates_lead_once(client, db):
    body, h = signed(wa_payload("77011112233", "wamid.1", "Здравствуйте, сколько стоит курс?"))
    assert (await client.post("/api/webhooks/meta", content=body, headers=h)).json()["stored"] == 1
    # Meta retry of the same message → nothing new
    assert (await client.post("/api/webhooks/meta", content=body, headers=h)).json()["stored"] == 0
    body, h = signed(wa_payload("77011112233", "wamid.2", "Есть группы вечером?"))
    await client.post("/api/webhooks/meta", content=body, headers=h)
    leads = list(await db.scalars(select(Lead)))
    assert len(leads) == 1 and leads[0].source == "whatsapp" and leads[0].phone == "+77011112233"
    conv = await db.scalar(select(Conversation))
    assert conv.unread == 2


async def test_instagram_lead_and_reply_window(client, db, owner_h):
    body, h = signed(ig_payload("17841400000000001", "ig.m1", "Хочу на пробный"))
    await client.post("/api/webhooks/meta", content=body, headers=h)
    convs = (await client.get("/api/inbox/conversations", headers=owner_h)).json()
    assert len(convs) == 1 and convs[0]["channel"] == "instagram" and convs[0]["lead"]["source"] == "instagram"
    cid = convs[0]["id"]
    r = await client.post(f"/api/inbox/conversations/{cid}/messages", headers=owner_h, json={"text": "Здравствуйте! Когда удобно?"})
    assert r.status_code == 201
    lead = await db.scalar(select(Lead))
    st = await db.get(LeadStage, lead.stage_id)
    assert st.code == "contacted" and lead.owner_id is not None  # first responder owns the lead
    conv = await db.get(Conversation, cid)
    conv.last_inbound_at = now() - timedelta(days=8)  # Instagram: a person may answer for 7 days
    await db.flush()
    r = await client.post(f"/api/inbox/conversations/{cid}/messages", headers=owner_h, json={"text": "Вы тут?"})
    assert r.status_code == 409


async def test_existing_student_does_not_become_lead(client, db, owner_h):
    bid = await branch_id(db, YANGI)
    r = await client.post("/api/students", headers=owner_h, json={"full_name": "Ерлан", "phone": "+77019998877", "branch_id": bid})
    assert r.status_code == 201
    body, h = signed(wa_payload("77019998877", "wamid.x", "Добрый день"))
    await client.post("/api/webhooks/meta", content=body, headers=h)
    assert await db.scalar(select(func.count()).select_from(Lead)) == 0
    c = await db.scalar(select(ExternalContact))
    assert c.student_id == r.json()["id"]


async def test_trial_bonus_once_and_sale_bonus(db, client, owner_h):
    bid = await branch_id(db, YANGI)
    sales = await make_staff(db, "sales", [YANGI], "+77080000001", "Продажник")
    teacher = await make_staff(db, "teacher", [YANGI], "+77080000002", "Учитель")
    office = await make_staff(db, "office_manager", [YANGI], "+77080000003", "Офис")
    sh, th, oh = await login(client, sales.phone), await login(client, teacher.phone), await login(client, office.phone)
    lead = (await client.post("/api/crm/leads", headers=sh, json={"full_name": "Мадина", "phone": "+77017776655", "branch_id": bid,
                                                               "age": 25})).json()
    dup = await client.post("/api/crm/leads", headers=sh, json={"full_name": "Мадина 2", "phone": "87017776655", "branch_id": bid})
    assert dup.status_code == 409
    g = (await client.post("/api/groups", headers=owner_h, json={"name": "EL-1", "branch_id": bid,
                                                                 "level_id": await level_id(db, "ELE"), "teacher_id": teacher.id})).json()
    room = await db.scalar(select(Room).where(Room.branch_id == bid))
    lesson = Lesson(branch_id=bid, group_id=g["id"], level_id=g["level_id"], teacher_id=teacher.id, room_id=room.id,
                    starts_at=now() + timedelta(minutes=30), ends_at=now() + timedelta(minutes=120))
    db.add(lesson)
    await db.flush()
    r = await client.post(f"/api/crm/leads/{lead['id']}/trial", headers=sh, json={"lesson_id": lesson.id})
    assert r.status_code == 200, r.text
    lesson.starts_at = now() - timedelta(minutes=5)
    await db.flush()
    roster = (await client.get(f"/api/lessons/{lesson.id}/attendance", headers=th)).json()
    assert roster["rows"][0]["is_trial"] is True
    for _ in range(2):  # re-marking must not pay twice
        r = await client.put(f"/api/lessons/{lesson.id}/attendance", headers=th,
                             json={"topic": "Тема урока", "marks": [{"lead_id": lead["id"], "status": "present", "trial_level_id": await level_id(db, "ELE"), "trial_note": "Читает, говорит слабо: Elementary"}]})
        assert r.status_code == 200, r.text
    bonuses = list(await db.scalars(select(Accrual).where(Accrual.kind == "trial_visit")))
    assert len(bonuses) == 1 and bonuses[0].user_id == sales.id and bonuses[0].amount == 2000
    # Sales person can't sell; office manager converts and takes the first payment
    # ...and only after the payment column: through the trial the person stays a lead, with no student card
    assert (await client.post(f"/api/crm/leads/{lead['id']}/convert", headers=oh, json={})).status_code == 400
    from app.services.crm import stage_by_code
    paid = await stage_by_code(db, "main", "paid")
    assert (await client.post(f"/api/crm/leads/{lead['id']}/stage", headers=owner_h, json={"stage_id": paid.id})).status_code == 200
    sid = (await client.post(f"/api/crm/leads/{lead['id']}/convert", headers=oh, json={})).json()["student_id"]
    await client.post(f"/api/groups/{g['id']}/members", headers=oh, json={"student_id": sid})
    assert (await client.post("/api/payments", headers=sh, json={"student_id": sid, "lessons": 8, "method": "cash"})).status_code == 403
    r = await client.post("/api/payments", headers=oh, json={"student_id": sid, "lessons": 8, "method": "kaspi"})
    assert r.status_code == 201, r.text
    kinds = {(a.kind, a.user_id, a.amount) for a in await db.scalars(select(Accrual))}
    assert ("sale", office.id, 2000) in kinds and ("trial_retention", teacher.id, 500) in kinds
    lead_row = await db.get(Lead, lead["id"])
    assert (await db.get(LeadStage, lead_row.stage_id)).code == "paid"
    # Refund reverses the sale-linked bonuses
    pid = r.json()["id"]
    rr = await client.post(f"/api/payments/{pid}/refund", headers=owner_h, json={"lessons": 8, "amount": 24000, "reason": "Переезд"})
    assert rr.status_code == 201 and rr.json()["bonuses_reversed"] == 2


async def test_qr_placement_creates_lead(db, client, owner_h):
    t = Test(kind="placement", title="Тест уровня", max_score=3, is_published=True,
             scale=[{"min": 0, "level_id": await level_id(db, "BEG")}, {"min": 2, "level_id": await level_id(db, "ELE")}])
    db.add(t)
    await db.flush()
    for i in range(3):
        db.add(Question(test_id=t.id, order=i, kind="single", text=f"Q{i}", options=["a", "b", "c"], correct=[1], points=1))
    await db.flush()
    bid = await branch_id(db, "Север")
    token = (await client.get(f"/api/branches/{bid}/qr", headers=owner_h)).json()["token"]
    assert (await client.get("/api/public/placement/1-forged")).status_code == 404
    pub = (await client.get(f"/api/public/placement/{token}")).json()
    assert "correct" not in pub["questions"][0]
    st = (await client.post(f"/api/public/placement/{token}/start", json={"name": "Тимур", "phone": "87075554433", "age": 16,
                                                                          "consent": True})).json()
    answers = {str(q["id"]): [1] for q in pub["questions"][:2]}
    r = await client.post("/api/public/placement/submit", json={"attempt_token": st["attempt_token"], "answers": answers})
    assert r.json() == {"score": 2, "max": 3, "level": "Elementary"}
    lead = await db.scalar(select(Lead))
    assert lead.source == "qr" and lead.branch_id == bid and lead.placement_score == 2
    again = await client.post("/api/public/placement/submit", json={"attempt_token": st["attempt_token"], "answers": answers})
    assert again.status_code == 400


def test_ig_graph_host_follows_token_type():
    from app.services.meta import _graph, _ig_graph
    assert _ig_graph("IGAAxyz").startswith("https://graph.instagram.com/")
    assert _ig_graph("EAAxyz").startswith("https://graph.facebook.com/")
    assert _graph().startswith("https://graph.facebook.com/v")


def test_template_params_follow_placeholder_order():
    from app.services.messaging import template_params
    assert template_params("{name}, урок {date} в {time}", {"time": "16:00", "name": "Аня", "date": "10.11"}) == ["Аня", "10.11", "16:00"]


async def test_unconfigured_whatsapp_never_logs_text(caplog):
    import logging

    from app.services import meta
    with caplog.at_level(logging.INFO, logger="meta"):
        res = await meta.wa_send_text("+77001234567", "код 123456")
    assert res.ok and "123456" not in caplog.text


async def test_instagram_comment_becomes_a_lead_and_gets_a_private_reply(client, db, owner_h, monkeypatch):
    from app.modules.inbox.service import comment_to_answer
    from app.services import meta

    own = "17841499999999999"
    payload = {"object": "instagram", "entry": [{"id": own, "time": 1, "changes": [
        {"field": "comments", "value": {"id": "c100", "text": "Сколько стоит курс?", "from": {"id": "9001", "username": "aigerim"},
                                        "media": {"id": "m1"}}},
        {"field": "comments", "value": {"id": "c101", "text": "Напишем вам в директ", "from": {"id": own, "username": "one.english"}}},
    ]}]}
    body, h = signed(payload)
    r = await client.post("/api/webhooks/meta", content=body, headers=h)
    assert r.json()["stored"] == 1  # the school's own answer is not a client
    await client.post("/api/webhooks/meta", content=body, headers=h)  # Meta retries: no duplicate
    convs = (await client.get("/api/inbox/conversations", headers=owner_h)).json()
    assert len(convs) == 1 and convs[0]["lead"]["source"] == "instagram" and "Сколько стоит" in convs[0]["last_preview"]
    assert convs[0]["contact"]["username"] == "aigerim"
    conv = await db.get(Conversation, convs[0]["id"])
    assert await comment_to_answer(db, conv) == "c100"
    sent = {}

    async def fake(url, token, payload):
        sent.update(payload)
        return meta.SendResult(True, external_id="out1")

    monkeypatch.setattr(meta, "_post", fake)
    monkeypatch.setattr(get_settings(), "ig_access_token", "IGAAtest")
    r = await client.post(f"/api/inbox/conversations/{conv.id}/messages", headers=owner_h, json={"text": "Здравствуйте! 25 000 в месяц"})
    assert r.status_code == 201 and sent["recipient"] == {"comment_id": "c100"}
    assert await comment_to_answer(db, conv) is None  # answered: the chat goes on in Direct


async def test_instagram_long_message_id_is_saved(client, db, owner_h):
    """Unified-login Instagram sends message ids well over 128 characters."""
    body, h = signed(ig_payload("17841400000000009", "aWdfZAG1f" + "x" * 300, "тест"))
    r = await client.post("/api/webhooks/meta", content=body, headers=h)
    assert r.status_code == 200
    convs = (await client.get("/api/inbox/conversations", headers=owner_h)).json()
    assert len(convs) == 1 and convs[0]["channel"] == "instagram"


async def test_instagram_name_comes_from_the_profile(client, db, owner_h, monkeypatch):
    from app import jobs
    from app.services import meta

    async def nobody(user_id):
        return None, None

    async def profile(user_id):
        return "Айгерим Сатова", "aigerim.s"

    monkeypatch.setattr(meta, "ig_profile", nobody)
    body, h = signed(ig_payload("17841400000000077", "ig.n1", "Здравствуйте"))
    await client.post("/api/webhooks/meta", content=body, headers=h)
    conv = (await client.get("/api/inbox/conversations", headers=owner_h)).json()[0]
    assert conv["lead"]["full_name"] == "Без имени"
    monkeypatch.setattr(meta, "ig_profile", profile)
    assert await jobs.instagram_names(db) == 1  # contacts saved before the name was known
    conv = (await client.get("/api/inbox/conversations", headers=owner_h)).json()[0]
    assert conv["lead"]["full_name"] == "Айгерим Сатова" and conv["contact"]["username"] == "aigerim.s"
    body, h = signed(ig_payload("17841400000000078", "ig.n2", "Сколько стоит?"))
    await client.post("/api/webhooks/meta", content=body, headers=h)
    names = {c["lead"]["full_name"] for c in (await client.get("/api/inbox/conversations", headers=owner_h)).json()}
    assert names == {"Айгерим Сатова"}


async def test_existing_student_writes_from_instagram_and_is_linked(client, db, owner_h, monkeypatch):
    from app.services import meta

    async def nobody(user_id):
        return None, None

    monkeypatch.setattr(meta, "ig_profile", nobody)
    bid = await branch_id(db, YANGI)
    sid = (await client.post("/api/students", headers=owner_h, json={"full_name": "Дана Ученица", "phone": "+77015550011",
                                                                    "branch_id": bid})).json()["id"]
    body, h = signed(ig_payload("17841400000000055", "ig.s1", "Во сколько урок?"))
    await client.post("/api/webhooks/meta", content=body, headers=h)
    conv = (await client.get("/api/inbox/conversations", headers=owner_h)).json()[0]
    lead_id = conv["lead"]["id"]
    # the manager types the phone into the lead: the platform says it is a student
    r = await client.patch(f"/api/crm/leads/{lead_id}", headers=owner_h, json={"phone": "+7 701 555 00 11"})
    assert r.json()["existing_student"] == {"id": sid, "full_name": "Дана Ученица"}
    r = await client.post(f"/api/crm/leads/{lead_id}/link-student", headers=owner_h, json={"student_id": sid})
    assert r.status_code == 200 and r.json() == {"student_id": sid}
    conv = (await client.get(f"/api/inbox/conversations/{conv['id']}", headers=owner_h)).json()
    assert conv["lead"] is None and conv["student"] == {"id": sid, "full_name": "Дана Ученица"}
    assert (await db.get(Lead, lead_id)).archived_at is not None
    body, h = signed(ig_payload("17841400000000055", "ig.s2", "Спасибо"))  # the next message makes no new lead
    await client.post("/api/webhooks/meta", content=body, headers=h)
    assert await db.scalar(select(func.count()).select_from(Lead)) == 1
    # straight from the chat, without a phone
    body, h = signed(ig_payload("17841400000000056", "ig.s3", "Здравствуйте"))
    await client.post("/api/webhooks/meta", content=body, headers=h)
    other = next(c for c in (await client.get("/api/inbox/conversations", headers=owner_h)).json() if c["lead"])
    r = await client.post(f"/api/inbox/conversations/{other['id']}/link-student", headers=owner_h, json={"student_id": sid})
    assert r.status_code == 200 and r.json()["lead"] is None and r.json()["student"]["id"] == sid


async def test_payment_typed_in_a_day_late_still_pays_the_bonuses(db, client, owner_h):
    """Owner 17.12.2026: a first payment typed in a day late (same month) still gives the sale and trial bonuses."""
    from datetime import date

    from app.modules.finance.payments import _late_ok
    from app.services.clock import today

    assert _late_ok(date(2026, 12, 10), date(2026, 12, 11)) and _late_ok(date(2026, 12, 8), date(2026, 12, 11))
    assert not _late_ok(date(2026, 12, 7), date(2026, 12, 11)) and not _late_ok(date(2026, 11, 30), date(2026, 12, 1))
    if today().day == 1:
        return
    bid = await branch_id(db, YANGI)
    sales = await make_staff(db, "sales", [YANGI], "+77080000011", "Продажник")
    teacher = await make_staff(db, "teacher", [YANGI], "+77080000012", "Учитель")
    sh, th = await login(client, sales.phone), await login(client, teacher.phone)
    lead = (await client.post("/api/crm/leads", headers=sh, json={"full_name": "Севгина", "phone": "+77017776611", "branch_id": bid})).json()
    g = (await client.post("/api/groups", headers=owner_h, json={"name": "EL-9", "branch_id": bid,
                                                                 "level_id": await level_id(db, "ELE"), "teacher_id": teacher.id})).json()
    room = await db.scalar(select(Room).where(Room.branch_id == bid))
    lesson = Lesson(branch_id=bid, group_id=g["id"], level_id=g["level_id"], teacher_id=teacher.id, room_id=room.id,
                    starts_at=now() + timedelta(minutes=30), ends_at=now() + timedelta(minutes=120))
    db.add(lesson)
    await db.flush()
    assert (await client.post(f"/api/crm/leads/{lead['id']}/trial", headers=sh, json={"lesson_id": lesson.id})).status_code == 200
    lesson.starts_at = now() - timedelta(minutes=5)
    await db.flush()
    await client.put(f"/api/lessons/{lesson.id}/attendance", headers=th, json={"topic": "Тема", "marks": [{"lead_id": lead["id"], "status": "present", "trial_level_id": await level_id(db, "ELE"), "trial_note": "Читает, говорит слабо: Elementary"}]})
    from app.services.crm import stage_by_code
    paid = await stage_by_code(db, "main", "paid")
    await client.post(f"/api/crm/leads/{lead['id']}/stage", headers=owner_h, json={"stage_id": paid.id})
    sid = (await client.post(f"/api/crm/leads/{lead['id']}/convert", headers=owner_h, json={})).json()["student_id"]
    await client.post(f"/api/groups/{g['id']}/members", headers=owner_h, json={"student_id": sid})
    r = await client.post("/api/payments", headers=owner_h, json={"student_id": sid, "lessons": 8, "method": "kaspi",
                                                                  "paid_on": (today() - timedelta(days=1)).isoformat()})
    assert r.status_code == 201, r.text
    kinds = {(a.kind, a.user_id) for a in await db.scalars(select(Accrual))}
    assert ("trial_retention", teacher.id) in kinds and any(k == "sale" for k, _ in kinds)
