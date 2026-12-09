"""Face ID report in the timesheet (owner, 09.12.2026): late lessons pay nothing, a fine for coming at the last
minutes, the days at work of the salaried staff."""
from datetime import datetime, time, timedelta

from sqlalchemy import select

from app.models import Accrual, FacePerson, Lesson, Room, StaffDay
from app.services import faceid
from app.services.clock import SCHOOL_TZ, at_local, period_of, today
from tests.conftest import branch_id, level_id, login, make_staff

YANGI = "Янги шахар"
HEAD = ["Идентификатор человека", "Имя", "Департамент", "Время", "Состояние посещения", "Точка проверки посещения",
        "Пользовательское название", "Источник данных", "Тип обращения", "Температуры", "Аварийный режим"]


def report_file(rows: list[tuple[str, str, datetime]]) -> bytes:
    """The device's file: an HTML table saved as .xls, the data rows are not closed properly."""
    td = lambda v: f'<td align="center" style="vnd.ms-excel.numberformat:@">{v}</td>\r\n'  # noqa: E731
    out = '<html><body><table class="PH"><tr>\r\n</tr></table><table class="Detail1"><tr><td colspan=11><b>Отчет об исходных записях</b></td></tr>\r\n'
    out += "<tr>" + "".join(td(h) for h in HEAD) + "</tr>\r\n<tr>"
    for pid, name, at in rows:
        out += "".join(td(v) for v in (f"'{pid}", name, "1 English", at.strftime("%Y-%m-%d %H:%M:%S"), "Нет",
                                       "Face ID_Дверь1", "-", "Журнал проведения карты", "-", "-", "-"))
    return (out + "</tr></table></body></html>").encode()


def test_names_of_the_device_find_the_staff_member():
    staff = [(1, "Касимова Аида"), (2, "Аманжол Сымбат"), (3, "Аружан Елтай"), (4, "Ажигулова Аружан"), (5, "Әлмырза Аружан")]
    assert faceid.match("Касимова Аид", staff) == 1
    assert faceid.match("Сымбат Аманжолов", staff) == 2
    assert faceid.match("Аружан Ажигулова", staff) == 4
    assert faceid.match("Аружан", staff) is None and faceid.match("Неизвестный Человек", staff) is None


async def test_face_id_report_late_lesson_unpaid_fine_and_days(client, db, owner_h):
    bid = await branch_id(db, YANGI)
    late = await make_staff(db, "teacher", [YANGI], "+77052229001", "Поздняя Айгерим")
    fined = await make_staff(db, "teacher", [YANGI], "+77052229002", "Ранний Марат")
    office = await make_staff(db, "office_manager", [YANGI], "+77052229003", "Окладная Дина")
    office.pay_scheme, office.salary = "salary", 260000
    await db.commit()
    rooms = list(await db.scalars(select(Room).where(Room.branch_id == bid)))
    day = today() - timedelta(days=1)
    if period_of(day) != period_of(today()):
        day = today()
    g = {}
    for i, t in enumerate((late, fined)):
        g[t.id] = (await client.post("/api/groups", headers=owner_h, json={"name": f"FID-{i}", "branch_id": bid,
                                                                           "level_id": await level_id(db, "ELE"), "teacher_id": t.id})).json()

    async def held(t, room, hh, mm=0):
        x = Lesson(branch_id=bid, group_id=g[t.id]["id"], level_id=g[t.id]["level_id"], teacher_id=t.id, room_id=room.id,
                   starts_at=at_local(day, time(hh, mm)), ends_at=at_local(day, time(hh, mm)) + timedelta(minutes=50))
        db.add(x)
        await db.flush()
        r = await client.put(f"/api/lessons/{x.id}/attendance", headers=owner_h, json={"topic": "Тема урока", "marks": [], "reason": "отметка за учителя"})
        assert r.status_code == 200, r.text
        return x

    a1, a2 = await held(late, rooms[0], 0, 10), await held(late, rooms[0], 2, 0)      # came 00:25: the first is late
    b1, b2 = await held(fined, rooms[1], 0, 30), await held(fined, rooms[1], 2, 0)    # came 00:27: three minutes before
    at = lambda hh, mm, ss=0: datetime.combine(day, time(hh, mm, ss), tzinfo=SCHOOL_TZ)  # noqa: E731
    data = report_file([("00000001", "Айгерим Поздняя", at(0, 25, 10)), ("00000001", "Айгерим Поздняя", at(4, 0)),
                        ("00000002", "Марат Ранний", at(0, 27)), ("00000003", "Дина Окладная", at(0, 5)),
                        ("00000009", "Кто Это", at(0, 6))])
    pay = lambda x: db.scalar(select(Accrual.amount).where(Accrual.kind == "lesson", Accrual.ref_id == x.id))  # noqa: E731
    assert await pay(a1) == 2500

    # a teacher may not load it; a wrong file is refused
    th = await login(client, late.phone)
    assert (await client.post("/api/payroll/face-id", headers=th, data={"branch_id": bid}, files={"file": ("r.xls", data)})).status_code == 403
    assert (await client.post("/api/payroll/face-id", headers=owner_h, data={"branch_id": bid}, files={"file": ("r.xls", b"hello")})).status_code == 400
    r = await client.post("/api/payroll/face-id", headers=owner_h, data={"branch_id": bid}, files={"file": ("r.xls", data)})
    assert r.status_code == 200, r.text
    assert r.json()["events"] == 5 and r.json()["added"] == 5 and r.json()["unmatched"] == 1
    again = await client.post("/api/payroll/face-id", headers=owner_h, data={"branch_id": bid}, files={"file": ("r.xls", data)})
    assert again.json()["added"] == 0  # the same report twice adds nothing

    rep = (await client.get(f"/api/payroll/face-id?branch_id={bid}&period={period_of(day)}", headers=owner_h)).json()
    who = {p["name"]: p for p in rep["people"]}
    assert who["Айгерим Поздняя"]["user_id"] == late.id and who["Кто Это"]["user_id"] is None
    assert [(x["kind"], x["minutes"]) for x in who["Айгерим Поздняя"]["lessons"]] == [("late", 16)]
    assert who["Айгерим Поздняя"]["late_lost"] == 2500
    assert [(x["kind"], x["minutes"]) for x in who["Марат Ранний"]["lessons"]] == [("fine", 3)]
    assert rep["todo"] > 0 and await pay(a1) == 2500  # nothing is written until «Рассчитать»

    r = await client.post("/api/payroll/face-id/apply", headers=owner_h, json={"branch_id": bid, "period": period_of(day)})
    assert r.status_code == 200 and r.json()["late"] == 1 and r.json()["fines"] == 1 and r.json()["days"] == 3, r.text
    assert await pay(a1) == 0 and await pay(a2) == 2500 and await pay(b1) == 2500 and await pay(b2) == 2500
    fines = [(a.user_id, a.amount) for a in await db.scalars(select(Accrual).where(Accrual.kind == "late_fine"))]
    assert fines == [(fined.id, -500)]
    assert await db.scalar(select(StaffDay.status).where(StaffDay.user_id == office.id, StaffDay.day == day)) == "work"
    salary = await db.scalar(select(Accrual.amount).where(Accrual.kind == "salary", Accrual.user_id == office.id))
    assert salary and 0 < salary < 260000  # one day of the month
    # marking the attendance again keeps the late lesson unpaid; a second «Рассчитать» changes nothing
    r = await client.put(f"/api/lessons/{a1.id}/attendance", headers=owner_h, json={"topic": "Тема урока", "marks": [], "reason": "правка"})
    assert r.status_code == 200 and await pay(a1) == 0
    r = await client.post("/api/payroll/face-id/apply", headers=owner_h, json={"branch_id": bid, "period": period_of(day)})
    assert r.json() == {"late": 0, "fines": 0, "days": 0, "undone": 0}
    rep = (await client.get(f"/api/payroll/face-id?branch_id={bid}&period={period_of(day)}", headers=owner_h)).json()
    assert rep["todo"] == 0

    # the unknown person is tied by hand; a wrong tie (the late teacher's passes were another person's) is taken back
    unknown = who["Кто Это"]["person_id"]
    assert (await client.put(f"/api/payroll/face-id/people/{unknown}", headers=owner_h, json={"user_id": late.id})).status_code == 409
    mine = await db.get(FacePerson, who["Айгерим Поздняя"]["person_id"])
    assert (await client.put(f"/api/payroll/face-id/people/{mine.id}", headers=owner_h, json={"user_id": None})).status_code == 200
    r = await client.post("/api/payroll/face-id/apply", headers=owner_h, json={"branch_id": bid, "period": period_of(day)})
    assert r.json()["undone"] == 1 and await pay(a1) == 2500
    pb = (await client.get(f"/api/payroll/person?user_id={fined.id}&period={period_of(day)}", headers=owner_h))
    assert pb.status_code == 200 and "late_fine" in pb.text


async def test_face_id_skips_off_site_rooms_and_only_shows_a_pass_an_hour_late(client, db, owner_h):
    bid = await branch_id(db, YANGI)
    t = await make_staff(db, "teacher", [YANGI], "+77052229011", "Выездная Сауле")
    await db.commit()
    rooms = list(await db.scalars(select(Room).where(Room.branch_id == bid)))
    r = await client.patch(f"/api/rooms/{rooms[1].id}", headers=owner_h, json={"name": rooms[1].name, "capacity": rooms[1].capacity, "off_site": True})
    assert r.status_code == 200 and r.json()["off_site"] is True, r.text
    day = today()
    g = (await client.post("/api/groups", headers=owner_h, json={"name": "FID-X", "branch_id": bid,
                                                                 "level_id": await level_id(db, "ELE"), "teacher_id": t.id})).json()
    ids = []
    for room, hh in ((rooms[0], 0), (rooms[1], 2)):
        x = Lesson(branch_id=bid, group_id=g["id"], level_id=g["level_id"], teacher_id=t.id, room_id=room.id,
                   starts_at=at_local(day, time(hh, 5)), ends_at=at_local(day, time(hh, 55)))
        db.add(x)
        await db.flush()
        assert (await client.put(f"/api/lessons/{x.id}/attendance", headers=owner_h, json={"topic": "Тема", "marks": [], "reason": "за учителя"})).status_code == 200
        ids.append(x.id)
    data = report_file([("00000021", "Сауле Выездная", datetime.combine(day, time(3, 30), tzinfo=SCHOOL_TZ))])
    assert (await client.post("/api/payroll/face-id", headers=owner_h, data={"branch_id": bid}, files={"file": ("r.xls", data)})).status_code == 200
    rep = (await client.get(f"/api/payroll/face-id?branch_id={bid}&period={period_of(day)}", headers=owner_h)).json()
    me = next(p for p in rep["people"] if p["user_id"] == t.id)
    assert [(x["lesson_id"], x["kind"]) for x in me["lessons"]] == [(ids[0], "check")] and me["late"] == 0
    r = await client.post("/api/payroll/face-id/apply", headers=owner_h, json={"branch_id": bid, "period": period_of(day)})
    assert r.json()["late"] == 0 and r.json()["fines"] == 0
    assert await db.scalar(select(Accrual.amount).where(Accrual.kind == "lesson", Accrual.ref_id == ids[0])) == 2500


async def test_smm_writes_news_but_gets_nothing_else(client, db, owner_h):
    """Owner, 09.12.2026: the SMM creates news and announcements; the right is its own, not «архивировать учеников»."""
    from tests.conftest import make_staff
    smm = await make_staff(db, "smm", ["Янги шахар"], "+77015550191", "Смм")
    sales = await make_staff(db, "sales", ["Янги шахар"], "+77015550192", "Продажи")
    sh, mh = await login(client, smm.phone), await login(client, sales.phone)
    post = {"kind": "announcement", "title": "Каникулы", "body": "С 31 декабря по 3 января уроков нет."}
    assert (await client.post("/api/news", headers=mh, json=post)).status_code == 403
    r = await client.post("/api/news", headers=sh, json=post)  # for every branch
    assert r.status_code == 201, r.text
    nid = r.json()["id"]
    seen = (await client.get("/api/news", headers=sh)).json()
    assert seen["can_create"] is True and seen["items"][0]["can_edit"] is True
    assert (await client.patch(f"/api/news/{nid}", headers=sh, json={"title": "Зимние каникулы"})).status_code == 200
    assert (await client.delete(f"/api/news/{nid}", headers=sh)).status_code == 204
    assert (await client.get("/api/students", headers=sh)).status_code == 403
    assert (await client.get("/api/news", headers=mh)).json()["can_create"] is False
