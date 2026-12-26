"""Owner's hiring files (26.12.2026): a labour-contract blank per position picked by the position in «Принять», the
terms each blank asks (hours, sums, a foreigner's permit), Kazakh dates, the director's requisites and the loader."""
from datetime import date, timedelta

from sqlalchemy import select

from app.models import Role
from app.models.hiring import HrDocument
from app.services import hiring as svc
from app.services.clock import now
from tests.conftest import branch_id, login, make_staff
from tests.test_dec24b import YANGI, _cand, _docx, _vacancy


def test_pick_and_texts():
    items = [{"code": "teacher", "title": "Преподаватель"}, {"code": "ielts", "title": "Преподаватель IELTS"},
             {"code": "sales", "title": "Менеджер отдела продаж"}, {"code": "office", "title": "Офис-менеджер"}]
    assert svc.pick_contract(items, "Преподаватель английского") == "teacher"
    assert svc.pick_contract(items, "Преподаватель IELTS") == "ielts"
    assert svc.pick_contract(items, "Менеджер по продажам") == "sales"
    assert svc.pick_contract(items, "Водитель") is None
    assert svc.date_kk(date(2026, 12, 26)) == "2026 жылғы «26» желтоқсан"
    assert svc.date_en(date(2026, 1, 5)) == "5 January 2026"
    assert svc.short_name("Иванова Мария Сергеевна") == "Иванова М.С."
    assert [svc.months_ru(n) for n in (1, 2, 5)] == ["1 месяц", "2 месяца", "5 месяцев"]


async def _hired(db, client, owner_h, position, **extra):
    bid = await branch_id(db, YANGI)
    v = await _vacancy(client, owner_h, bid, db=db)
    c = await _cand(client, owner_h, v["id"], bid)
    teacher = await db.scalar(select(Role).where(Role.code == "teacher"))
    start = (now() + timedelta(days=10)).date().isoformat()
    offer = {"role_id": teacher.id, "branch_id": bid, "position": position, "pay_scheme": "rates", "start": start}
    r = await client.post(f"/api/hiring/candidates/{c['id']}/offer", headers=owner_h, json=offer)
    assert r.status_code == 200, r.text
    if r.json()["offer"]["status"] == "asked":
        assert (await client.post(f"/api/hiring/candidates/{c['id']}/offer/approve", headers=owner_h, json={"approve": True})).status_code == 200
    hire = {"role_ids": [teacher.id], "branch_ids": [bid], "position": position, "start": start, "pay_scheme": "rates",
            "probation_months": 3, "hire_data": {"doc": "№ 012345678 МВД РК", "iin": "900101300123", "address": "Шымкент",
                                                 "iban": "KZ12 3456 7890 1234 5678"}, **extra}
    r = await client.post(f"/api/hiring/candidates/{c['id']}/hire", headers=owner_h, json=hire)
    assert r.status_code == 200, r.text
    return c


async def test_contract_per_position(db, client, owner, owner_h, tmp_path, monkeypatch):
    from app.core.config import get_settings
    from app.services.study_reference import save_legal
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path))
    await save_legal(db, "ИП «Школа»", "Директор Д.Д.", owner.id)
    await db.commit()
    up = lambda code, title, text: client.post("/api/hiring/templates/labour_contract", headers=owner_h,  # noqa: E731
                                               data={"code": code, "title": title}, files={"file": ("t.docx", _docx(text))})
    assert (await up("teacher", "Преподаватель", "Договор {{ contract_no }} {{ employee_name }} {{ trial_rate }}")).status_code == 200
    r = await up("ielts", "Преподаватель IELTS", "Договор {{ contract_no }} {{ employee_name }} {{ doc_date_kk }} {{ pay_amount }} "
                 "{{ work_time }} {{ probation_kk }} {{ employee_iban }} {{ employer_document }}")
    assert r.status_code == 200 and "pay_amount" in r.json()["fields"]
    assert (await up("Bad code!", "X", "{{ employee_name }}")).status_code == 400
    lst = (await client.get("/api/hiring/contracts", headers=owner_h, params={"position": "Преподаватель IELTS"})).json()
    assert lst["pick"] == "ielts" and {"pay_amount", "work_time"} <= set(next(i for i in lst["items"] if i["code"] == "ielts")["terms"])
    # «Принять» with the position: the IELTS blank, the terms not given yet → the contract waits
    c = await _hired(db, client, owner_h, "Преподаватель IELTS", terms={"work_time": "суббота 10:00–15:00", "bogus": "x"})
    d = await db.scalar(select(HrDocument).where(HrDocument.candidate_id == c["id"], HrDocument.kind == "labour_contract"))
    assert d.template == "ielts" and d.status == "waiting"
    v, missing = await svc.doc_values(db, d)
    assert set(missing) == {"pay_amount", "employer_document"} and v["probation_kk"] == "3 ай" and v["employee_iban"] == "KZ123456789012345678"
    assert "желтоқсан" in v["doc_date_kk"] or "жылғы" in v["doc_date_kk"]
    # the director's requisites: only who makes the documents sees them
    assert (await client.put("/api/hiring/settings", headers=owner_h, json={"employer": {"document": "№ 1 МВД", "reg": "№ 2"}})).status_code == 200
    meth = await make_staff(db, "sales", [YANGI], "+77010000095", "Методист")
    role = Role(name="Методист", code="methodist_y")
    db.add(role)
    await db.flush()
    from app.models import RolePermission, UserRole
    db.add(RolePermission(role_id=role.id, module="hiring", action="vacancies", scope="network"))
    db.add(RolePermission(role_id=role.id, module="hiring", action="view", scope="network"))
    db.add(UserRole(user_id=meth.id, role_id=role.id))
    await db.commit()
    mh = await login(client, meth.phone)
    assert (await client.get("/api/hiring/settings", headers=mh)).json()["employer"]["document"] == "•••"
    assert (await client.put("/api/hiring/settings", headers=mh, json={"employer": {"document": "x"}})).status_code == 403
    # the sum is typed after «Принять»: the contract is ready and its PDF is made from the IELTS blank
    r = await client.put(f"/api/hiring/candidates/{c['id']}/terms", headers=owner_h,
                         json={"terms": {"work_time": "суббота 10:00–15:00", "pay_amount": "25 000"}})
    assert r.status_code == 200, r.text
    await db.refresh(d)
    assert d.status == "ready"
    r = await client.get(f"/api/hiring/docs/{d.id}/pdf", headers=owner_h)
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    row = next(x for x in (await client.get("/api/hiring/docs", headers=owner_h)).json() if x["id"] == d.id)
    assert row["template_title"] == "Преподаватель IELTS"
    assert (await client.put(f"/api/hiring/candidates/{c['id']}/terms", headers=owner_h, json={"terms": {"pay_amount": "abc"}})).status_code == 400
    # another blank can be chosen while unsigned; a switched-off blank is not offered
    assert (await client.put(f"/api/hiring/candidates/{c['id']}/terms", headers=owner_h, json={"contract": "teacher", "terms": {}})).status_code == 200
    await db.refresh(d)
    assert d.template == "teacher" and d.status == "waiting"  # the teacher's blank asks the trial lesson rate
    assert (await client.delete("/api/hiring/templates/labour_contract/teacher", headers=owner_h)).status_code == 200
    assert [i["code"] for i in (await client.get("/api/hiring/contracts", headers=owner_h)).json()["items"]] == ["ielts"]


async def test_loader(db, tmp_path, monkeypatch, capsys):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "storage_dir", str(tmp_path / "st"))
    src = tmp_path / "in"
    src.mkdir()
    (src / "order.docx").write_bytes(_docx("Приказ {{ doc_no }} {{ employee_name }} {{ term }}"))
    (src / "cleaner.docx").write_bytes(_docx("Договор {{ employee_name }} {{ work_time }}"))
    (src / "broken.docx").write_bytes(_docx("{{ employee_name }} {{ nope }}"))
    await svc.load_templates(db, str(src), False)
    out = capsys.readouterr().out
    assert "Бланков 2, с ошибками 1" in out and not await svc.contracts(db)
    await svc.load_templates(db, str(src), True)
    assert [(t["code"], t["title"]) for t in await svc.contracts(db)] == [("cleaner", "Уборщик помещений")]
    assert await svc.template(db, "hire_order")
