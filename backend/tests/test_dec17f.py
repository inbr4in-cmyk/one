"""Owner 17.12.2026: contracts for every student automatically; numbers continue the cards' ones, from 2027 from 1."""
import io
import zipfile

from sqlalchemy import select

from app.models import Contract, Student
from app.services import contract as svc
from tests.conftest import branch_id, login, make_staff
from tests.test_core_learning import _student

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _docx(extra: str = "") -> bytes:
    """A tiny Word file with the template's kinds of content (made up text, not the school's template)."""
    p = lambda t, style="", num="": (f'<w:p><w:pPr>{style}{num}</w:pPr><w:r><w:t xml:space="preserve">{t}</w:t></w:r></w:p>')  # noqa: E731
    h1 = '<w:pStyle w:val="Heading1"/>'
    n = lambda lvl: f'<w:numPr><w:ilvl w:val="{lvl}"/><w:numId w:val="2"/></w:numPr>'  # noqa: E731
    body = (p("ДОГОВОР № {{ contract_no }}") + p("{{ contract_date_text }}") + p("Раздел", h1, n(0)) + p("Пункт {{ customer_name }}", "", n(1))
            + p("{{ book_clause }}", "", n(1)) + extra
            + '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Ученик</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>{{ student_name }}</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
    num = (f'<w:numbering {W}><w:abstractNum w:abstractNumId="2"><w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl>'
           '<w:lvl w:ilvl="1"><w:numFmt w:val="decimal"/><w:lvlText w:val="%1.%2."/></w:lvl></w:abstractNum>'
           '<w:num w:numId="2"><w:abstractNumId w:val="2"/></w:num></w:numbering>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f'<w:document {W}><w:body>{body}</w:body></w:document>')
        z.writestr("word/numbering.xml", num)
    return buf.getvalue()


async def test_numbers_continue_and_restart(db, client, owner_h, monkeypatch):
    bid = await branch_id(db, "Янги шахар")
    a = await _student(db, client, owner_h, bid, "Старый Номер", "+77051110001")
    b = await _student(db, client, owner_h, bid, "Телефон Вместо Номера", "+77051110002")
    # the cards had numbers before contracts existed: they are kept; a phone typed into the field is replaced
    await db.execute(Contract.__table__.delete())
    sa, sb = await db.get(Student, a["id"]), await db.get(Student, b["id"])
    sa.contract_no, sb.contract_no = "121", "77763600082"
    await db.commit()
    prev = await svc.backfill(db, False)
    assert prev["saved"] is False and await db.scalar(select(Contract.id)) is None
    out = await svc.backfill(db, True)
    assert out["phone_fixed"] == 1 and out["kept"] >= 1
    ca = await db.scalar(select(Contract).where(Contract.student_id == a["id"]))
    cb = await db.scalar(select(Contract).where(Contract.student_id == b["id"]))
    assert ca.number == "121" and int(cb.number) >= 122 and cb.contract_date is not None
    await db.refresh(sb)
    assert sb.contract_no == cb.number
    # a new student gets the next number at once
    c = await _student(db, client, owner_h, bid, "Новый Ученик", "+77051110003")
    cc = await db.scalar(select(Contract).where(Contract.student_id == c["id"]))
    assert cc is not None and int(cc.number) == max(int(cb.number), 121) + 1
    # from 2027 the counter starts again from 1 and the number carries the year
    from datetime import date
    monkeypatch.setattr(svc, "today", lambda: date(2027, 1, 5))
    d = await _student(db, client, owner_h, bid, "Январский Ученик", "+77051110004")
    cd = await db.scalar(select(Contract).where(Contract.student_id == d["id"]))
    assert cd.number == "1" and cd.year == 2027 and cd.seq == 1  # owner: just 1, 2, 3
    # an old 2026 contract № 1 and the 2027 № 1 live side by side; editing the card keeps the number
    r = await client.patch(f"/api/students/{d['id']}", headers=owner_h, json={"contract_no": "1"})
    assert r.status_code == 200, r.text


async def test_contract_card_pdf_and_scan(db, client, owner_h):
    bid = await branch_id(db, "Янги шахар")
    st = await _student(db, client, owner_h, bid, "Договор Ученик", "+77051110011")
    r = await client.get(f"/api/students/{st['id']}/contract", headers=owner_h)
    assert r.status_code == 200, r.text
    c = r.json()["contract"]
    keys = {m["key"] for m in c["missing"]}
    assert c["status"] == "waiting" and {"template", "payment"} <= keys and "customer_iin" not in keys
    assert c["customer"]["relation"] == "Мать" and c["customer"]["name"] == "Сауле Нурланова"
    # the PDF needs the owner's template first
    assert (await client.get(f"/api/contracts/{c['id']}/pdf", headers=owner_h)).status_code == 400
    bad = await client.post("/api/contracts/template", headers=owner_h, files={"file": ("t.docx", _docx("<w:p><w:r><w:t>{{ secret_field }}</w:t></w:r></w:p>"))})
    assert bad.status_code == 400 and "secret_field" in bad.text
    ok = await client.post("/api/contracts/template", headers=owner_h, files={"file": ("t.docx", _docx())})
    assert ok.status_code == 200 and ok.json()["version"] == 1
    assert (await client.put(f"/api/students/{st['id']}/contract", headers=owner_h, json={"iin": "123456789012"})).status_code == 400
    r = await client.put(f"/api/students/{st['id']}/contract", headers=owner_h,
                         json={"iin": "900101300017", "document": "Уд. 012345678", "address": "г. Шымкент", "book_kind": "free", "photo_ok": False})
    assert r.status_code == 200, r.text
    c = r.json()["contract"]
    assert c["customer"]["iin_tail"].endswith("0017")
    row = await db.get(Contract, c["id"])
    await db.refresh(row)
    assert "900101300017" not in str(row.customer)  # stored encrypted
    pdf = await client.get(f"/api/contracts/{c['id']}/pdf", headers=owner_h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    import pymupdf
    text = "".join(pg.get_text() for pg in pymupdf.open("pdf", pdf.content))
    assert "{{" not in text and c["number"] in text and "Сауле Нурланова" in text and "1.1." in text and "без дополнительной платы" in text
    # a teacher has no access; the signed scan freezes the contract
    t = await make_staff(db, "teacher", ["Янги шахар"], "+77080001777", "Учитель Договор")
    th = await login(client, t.phone)
    assert (await client.get(f"/api/contracts/{c['id']}/pdf", headers=th)).status_code == 403
    up = await client.post(f"/api/contracts/{c['id']}/scan", headers=owner_h, files={"file": ("s.pdf", b"%PDF-1.4 test")})
    assert up.status_code == 200 and up.json()["status"] == "signed"
    assert (await client.put(f"/api/students/{st['id']}/contract", headers=owner_h, json={"address": "другой"})).status_code == 409
    j = (await client.get("/api/contracts?status=signed", headers=owner_h)).json()
    assert any(x["id"] == c["id"] for x in j["items"]) and j["counts"].get("signed", 0) >= 1


async def test_contract_customer_by_age(db, client, owner_h):
    from datetime import date
    from app.models import Student
    bid = await branch_id(db, "Янги шахар")
    st = await _student(db, client, owner_h, bid, "Взрослый Ученик", "+77051110021")
    row = await db.get(Student, st["id"])
    row.birth_date = date(1995, 3, 1)
    await db.commit()
    c = (await client.get(f"/api/students/{st['id']}/contract", headers=owner_h)).json()["contract"]
    assert c["customer"]["by_age"] is True and c["customer"]["self"] and c["customer"]["name"] == "Взрослый Ученик"
    row = await db.get(Student, st["id"])
    row.birth_date = date(2015, 3, 1)
    await db.commit()
    c = (await client.get(f"/api/students/{st['id']}/contract", headers=owner_h)).json()["contract"]
    assert c["customer"]["by_age"] is True and not c["customer"]["self"] and c["customer"]["name"] == "Сауле Нурланова"
