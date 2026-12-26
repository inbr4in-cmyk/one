"""Owner's ТЗ «Найм» (24.12.2026), stage 1: vacancies, the hiring funnel, candidates with duplicates, interviews with
score sheets (an interviewer sees only his candidates), refusal with a reason and the reserve, the offer approved by the
owner, the trainee who sees only his training, «Принять» (the same account, no duplicate) and the HR documents."""
import io
import zipfile
from datetime import timedelta

from sqlalchemy import select

from app.models import AuditLog, Role, RolePermission, Task, User
from app.models.assessment import Course
from app.models.hiring import Candidate, HireStage, HrDocument, Interview
from app.services import hiring as svc
from app.services.clock import now
from tests.conftest import PASSWORD, branch_id, login, make_staff

YANGI = "Янги шахар"


def _docx(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("word/document.xml", '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>")
    return buf.getvalue()


async def _vacancy(client, h, bid, role_code="teacher", db=None):
    role = await db.scalar(select(Role).where(Role.code == role_code))
    r = await client.post("/api/hiring/vacancies", headers=h, json={"title": "Учитель английского", "role_id": role.id, "branch_ids": [bid],
                                                                    "status": "open", "pay_scheme": "rates"})
    assert r.status_code == 201, r.text
    return r.json()


async def _cand(client, h, vid, bid, phone="+77071234567", name="Иванова Мария", **kw):
    r = await client.post("/api/hiring/candidates", headers=h, json={"full_name": name, "phone": phone, "vacancy_id": vid, "branch_id": bid,
                                                                    "source": "hh", "consent": True, "salary_expect": "300 000", **kw})
    assert r.status_code == 201, r.text
    return r.json()


async def test_funnel_card_duplicates_and_rights(db, client, owner, owner_h):
    bid = await branch_id(db, YANGI)
    v = await _vacancy(client, owner_h, bid, db=db)
    c = await _cand(client, owner_h, v["id"], bid)
    assert c["full"] and c["salary_expect"] == "300 000" and c["stage_id"]
    t = await db.scalar(select(Task).where(Task.link_type == "candidate", Task.link_id == c["id"]))
    assert t and t.extra["hire"] == "review" and t.title.startswith("Разобрать отклик")
    # the same phone: refused unless forced; a staff member's phone is found too
    r = await client.post("/api/hiring/candidates", headers=owner_h, json={"full_name": "Другая", "phone": "87071234567", "source": "hh"})
    assert r.status_code == 409 and "Иванова" in r.text
    dup = (await client.post("/api/hiring/candidates/check", headers=owner_h, json={"phone": owner.phone})).json()
    assert dup and dup[0]["kind"] == "staff"
    # stages: «Пробный урок» only for teacher vacancies; won/lost only through their buttons
    stages = {s["code"]: s["id"] for s in (await client.get("/api/hiring/meta", headers=owner_h)).json()["stages"]}
    assert (await client.post(f"/api/hiring/candidates/{c['id']}/stage", headers=owner_h, json={"stage_id": stages["hired"]})).status_code == 400
    r = await client.post(f"/api/hiring/candidates/{c['id']}/stage", headers=owner_h, json={"stage_id": stages["demo"]})
    assert r.status_code == 200 and r.json()["stage_id"] == stages["demo"]
    assert any(e["kind"] == "stage" for e in r.json()["events"])
    # sales: nothing of hiring; branch admin of the other branch: not this card; a seller cannot see salary expectations
    sales = await make_staff(db, "sales", [YANGI], "+77010000077", "Продажник")
    sh = await login(client, sales.phone)
    assert (await client.get("/api/hiring/candidates", headers=sh)).json() == []
    assert (await client.get(f"/api/hiring/candidates/{c['id']}", headers=sh)).status_code == 403
    assert (await client.get("/api/hiring/meta", headers=sh)).json()["rights"]["view"] is False
    adm = await make_staff(db, "branch_admin", ["Север"], "+77010000078", "Админ Север")
    ah = await login(client, adm.phone)
    assert (await client.get(f"/api/hiring/candidates/{c['id']}", headers=ah)).status_code == 403
    adm2 = await make_staff(db, "branch_admin", [YANGI], "+77010000079", "Админ Янги")
    a2 = await login(client, adm2.phone)
    card = (await client.get(f"/api/hiring/candidates/{c['id']}", headers=a2)).json()
    assert card["full"] and card["salary_expect"] is None  # no «pii» right


async def test_interview_scores_only_own_cards(db, client, owner, owner_h):
    bid = await branch_id(db, YANGI)
    v = await _vacancy(client, owner_h, bid, db=db)
    c = await _cand(client, owner_h, v["id"], bid)
    other = await _cand(client, owner_h, v["id"], bid, phone="+77077777777", name="Петров Пётр")
    t1 = await make_staff(db, "teacher", [YANGI], "+77010000081", "Учитель Один")
    t2 = await make_staff(db, "teacher", [YANGI], "+77010000082", "Учитель Два")
    at = (now() + timedelta(days=1)).replace(microsecond=0)
    r = await client.post(f"/api/hiring/candidates/{c['id']}/interviews", headers=owner_h,
                          json={"starts_at": at.isoformat(), "minutes": 45, "branch_id": bid, "interviewer_ids": [t1.id]})
    assert r.status_code == 200, r.text
    iv = r.json()["interviews"][0]
    # the same interviewer at the same time for another candidate: busy
    r = await client.post(f"/api/hiring/candidates/{other['id']}/interviews", headers=owner_h,
                          json={"starts_at": (at + timedelta(minutes=15)).isoformat(), "interviewer_ids": [t1.id]})
    assert r.status_code == 409 and "Учитель Один" in r.text
    h1, h2 = await login(client, t1.phone), await login(client, t2.phone)
    mine = (await client.get("/api/hiring/candidates", headers=h1)).json()
    assert [x["id"] for x in mine] == [c["id"]] and mine[0]["phone"] is None
    card = (await client.get(f"/api/hiring/candidates/{c['id']}", headers=h1)).json()
    assert card["full"] is False and card["phone"] is None and card["events"] == [] and card["salary_expect"] is None
    assert (await client.get(f"/api/hiring/candidates/{other['id']}", headers=h1)).status_code == 403
    sheet = {"answers": [{"name": "Разговорный английский", "weight": 2, "score": 5}, {"name": "Методика", "weight": 1, "score": 2}],
             "verdict": "yes", "comment": "Сильный английский"}
    assert (await client.put(f"/api/hiring/interviews/{iv['id']}/score", headers=h2, json=sheet)).status_code == 403
    r = await client.put(f"/api/hiring/interviews/{iv['id']}/score", headers=h1, json=sheet)
    assert r.status_code == 200 and r.json()["score"] == 4.0
    assert r.json()["interviews"][0]["scores"][0]["mine"] is True
    # the interview task of the interviewer is closed by his sheet
    t = await db.scalar(select(Task).where(Task.link_type == "candidate", Task.link_id == c["id"], Task.extra["hire"].astext == f"interview:{iv['id']}:{t1.id}"))
    assert t.status == "done"


async def test_reject_reason_and_reserve(db, client, owner, owner_h):
    bid = await branch_id(db, YANGI)
    v = await _vacancy(client, owner_h, bid, db=db)
    c = await _cand(client, owner_h, v["id"], bid)
    assert (await client.post(f"/api/hiring/candidates/{c['id']}/reject", headers=owner_h, json={"reason": "Просто так"})).status_code == 400
    assert (await client.post(f"/api/hiring/candidates/{c['id']}/reject", headers=owner_h, json={"reason": "Другое"})).status_code == 400
    teacher = await db.scalar(select(Role).where(Role.code == "teacher"))
    r = await client.post(f"/api/hiring/candidates/{c['id']}/reject", headers=owner_h,
                          json={"reason": "Не устроил график", "reserve": True, "reserve_role_id": teacher.id})
    assert r.status_code == 200 and r.json()["lost_reason"] == "Не устроил график"
    st = await db.get(HireStage, r.json()["stage_id"])
    assert st.code == "reserve"
    res = (await client.get(f"/api/hiring/vacancies/{v['id']}/reserve", headers=owner_h)).json()
    assert [x["id"] for x in res] == [c["id"]]
    msg = (await client.get(f"/api/hiring/candidates/{c['id']}/message?kind=reject&lang=kk", headers=owner_h)).json()
    assert "One English" in msg["text"] and msg["wa"].startswith("https://wa.me/77071234567")


async def test_offer_intern_hire_docs(db, client, owner, owner_h, tmp_path, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path))
    bid = await branch_id(db, YANGI)
    # the methodist leads hiring by default (rights given to a role named «Методист»)
    meth = Role(name="Методист", code="methodist_x")
    db.add(meth)
    await db.flush()
    for a in ("view", "edit", "vacancies", "decide"):
        db.add(RolePermission(role_id=meth.id, module="hiring", action=a, scope="network"))
    m = await make_staff(db, "sales", [YANGI], "+77010000090", "Методист Айжан")
    from app.models import UserRole
    db.add(UserRole(user_id=m.id, role_id=meth.id))
    await db.flush()
    mh = await login(client, m.phone)
    v = await _vacancy(client, mh, bid, db=db)
    assert v["owner"] == "Методист Айжан"
    c = await _cand(client, mh, v["id"], bid)
    teacher = await db.scalar(select(Role).where(Role.code == "teacher"))
    offer = {"role_id": teacher.id, "branch_id": bid, "position": "Учитель английского", "pay_scheme": "rates",
             "start": (now() + timedelta(days=10)).date().isoformat()}
    r = await client.post(f"/api/hiring/candidates/{c['id']}/offer", headers=mh, json=offer)
    assert r.status_code == 200 and r.json()["offer"]["status"] == "asked"
    task = await db.scalar(select(Task).where(Task.link_id == c["id"], Task.extra["hire"].astext == "offer"))
    assert task and task.title.startswith("Согласовать оффер")
    mentor = await make_staff(db, "teacher", [YANGI], "+77010000091", "Наставник")
    intern_body = {"mentor_id": mentor.id, "days": 5, "password": PASSWORD}
    assert (await client.post(f"/api/hiring/candidates/{c['id']}/intern", headers=mh, json=intern_body)).status_code == 400
    assert (await client.post(f"/api/hiring/candidates/{c['id']}/offer/approve", headers=mh, json={"approve": True})).status_code == 403
    r = await client.post(f"/api/hiring/candidates/{c['id']}/offer/approve", headers=owner_h, json={"approve": True})
    assert r.json()["offer"]["status"] == "approved"
    # the trainee: phone login, only his training (courses of the teacher role), no students
    r = await client.post(f"/api/hiring/candidates/{c['id']}/intern", headers=mh, json=intern_body)
    assert r.status_code == 200, r.text
    uid = r.json()["user_id"]
    db.add(Course(title="Курс учителя", role_codes=["teacher"]))
    db.add(Course(title="Курс продаж", role_codes=["sales"]))
    await db.flush()
    ih = await login(client, "+77071234567")
    titles = [x["title"] for x in (await client.get("/api/training/courses", headers=ih)).json()]
    assert "Курс учителя" in titles and "Курс продаж" not in titles
    assert (await client.get("/api/students", headers=ih)).status_code == 403
    assert (await client.get("/api/payments", headers=ih)).status_code == 403
    assert (await client.get("/api/hiring/candidates", headers=ih)).json() == []
    # «Принять»: the same account becomes the teacher's, the HR documents are prepared, tasks go out
    hire = {"role_ids": [teacher.id], "branch_ids": [bid], "position": "Учитель английского", "start": offer["start"],
            "pay_scheme": "rates", "hire_data": {"doc": "№ 012345678 МВД РК", "iin": "900101300123", "address": "Шымкент"}}
    assert (await client.post(f"/api/hiring/candidates/{c['id']}/hire", headers=mh, json=hire)).status_code == 403  # no «hire» right
    r = await client.post(f"/api/hiring/candidates/{c['id']}/hire", headers=owner_h, json=hire)
    assert r.status_code == 200, r.text
    assert r.json()["user_id"] == uid and r.json()["employment_status"] == "onboarding"
    assert await db.scalar(select(User.id).where(User.phone == "+77071234567")) == uid
    u = await db.get(User, uid, populate_existing=True)
    assert u.intern_role is None and {ur.role.code for ur in u.roles} == {"teacher"}
    cand = await db.get(Candidate, c["id"], populate_existing=True)
    assert "900101300123" not in str(cand.hire_data)  # sealed
    docs = list(await db.scalars(select(HrDocument).where(HrDocument.candidate_id == c["id"]).order_by(HrDocument.kind)))
    assert [d.kind for d in docs] == ["hire_order", "labour_contract"] and docs[0].number == "1-к"
    kinds = {t.extra["hire"] for t in await db.scalars(select(Task).where(Task.link_id == c["id"], Task.auto_kind == "hiring"))}
    assert {"hired_admin", "hired_print", "hired_sign"} <= kinds
    # documents: a template from the school, then the PDF; the signed scan makes the employee «Работает»
    order = docs[0]
    assert (await client.get(f"/api/hiring/docs/{order.id}/pdf", headers=owner_h)).status_code == 400
    bad = _docx("{{ employee_name }} {{ secret_field }}")
    r = await client.post("/api/hiring/templates/hire_order", headers=owner_h, files={"file": ("t.docx", bad)})
    assert r.status_code == 400 and "secret_field" in r.text
    r = await client.post("/api/hiring/templates/hire_order", headers=owner_h,
                          files={"file": ("t.docx", _docx("Приказ {{ doc_no }}: принять {{ employee_name }} на должность {{ position }} с {{ hire_date }}. {{ director }}"))})
    assert r.status_code == 200, r.text
    r = await client.get(f"/api/hiring/docs/{order.id}/pdf", headers=owner_h)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    journal = (await client.get("/api/hiring/docs", headers=owner_h)).json()
    row = next(d for d in journal if d["id"] == order.id)
    assert row["missing"] == ["director"]  # the school's requisites are not typed yet
    r = await client.post(f"/api/hiring/docs/{order.id}/scan", headers=owner_h, files={"file": ("s.pdf", b"%PDF-1.4 scan")})
    assert r.status_code == 200 and r.json()["status"] == "signed"
    cand = await db.get(Candidate, c["id"], populate_existing=True)
    assert cand.employment_status == "working"
    assert await db.scalar(select(AuditLog.id).where(AuditLog.action == "hiring.doc_view"))
    sales = await make_staff(db, "sales", [YANGI], "+77010000092", "Продажник")
    assert (await client.get("/api/hiring/docs", headers=await login(client, sales.phone))).status_code == 403


async def test_tick_hanging_and_reminders(db, client, owner, owner_h):
    bid = await branch_id(db, YANGI)
    v = await _vacancy(client, owner_h, bid, db=db)
    c = await _cand(client, owner_h, v["id"], bid)
    cand = await db.get(Candidate, c["id"])
    cand.stage_changed_at = now() - timedelta(days=4)
    t1 = await make_staff(db, "teacher", [YANGI], "+77010000095", "Учитель")
    db.add(Interview(candidate_id=cand.id, starts_at=now() + timedelta(hours=2), interviewer_ids=[t1.id]))
    past = Interview(candidate_id=cand.id, starts_at=now() - timedelta(hours=4), minutes=45, interviewer_ids=[t1.id])
    db.add(past)
    await db.flush()
    n = await svc.tick(db)
    assert n["hang"] == 1 and n["remind"] == 1 and n["form"] == 1
    kinds = {t.extra["hire"] for t in await db.scalars(select(Task).where(Task.link_id == cand.id, Task.auto_kind == "hiring"))}
    assert "hang:new" in kinds and f"form:{past.id}" in kinds
    n = await svc.tick(db)
    assert n == {"hang": 0, "remind": 0, "form": 0, "intern": 0}
    assert svc.add_work_hours(now(), 24) > now() + timedelta(hours=23)
