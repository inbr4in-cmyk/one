"""Owner, 18.12.2026: brothers and sisters have one mother: her number may repeat as the parent of several children,
one parent cabinet sees them all."""
from sqlalchemy import select

from app.models import Student, StudentGuardian, User
from app.models.identity import UserKind
from tests.test_core_learning import _setup


async def _new(client, h, bid, name, phone=None, guardians=(), account=True):
    r = await client.post("/api/students", headers=h, json={"full_name": name, "phone": phone, "branch_id": bid,
                                                             "create_account": account, "guardians": list(guardians)})
    assert r.status_code == 201, r.text
    return r.json()


async def test_one_mother_many_children(db, client, owner_h):
    bid, *_ = await _setup(db, client, owner_h)
    mom = {"full_name": "Айгуль Ана", "phone": "+77057770001", "relation": "мама"}
    a = await _new(client, owner_h, bid, "Бала Бірінші", "+77057770011", [mom])
    b = await _new(client, owner_h, bid, "Бала Екінші", None, [mom])
    # a third child whose card got the mother's number: no error, linked to the same cabinet
    c = await _new(client, owner_h, bid, "Бала Үшінші", "+77057770001")
    # the mother's own number typed on the card and as parent in one go
    d = await _new(client, owner_h, bid, "Бала Төртінші", "+77057770002", [{**mom, "phone": "+77057770002"}])
    u = await db.scalar(select(User).where(User.phone == "+77057770001"))
    assert u.kind == UserKind.PARENT
    kids = set(await db.scalars(select(StudentGuardian.student_id).where(StudentGuardian.user_id == u.id)))
    assert kids == {a["id"], b["id"], c["id"]}
    assert (await db.get(Student, d["id"])).user_id is None


async def test_child_account_number_becomes_family_cabinet(db, client, owner_h):
    bid, *_ = await _setup(db, client, owner_h)
    a = await _new(client, owner_h, bid, "Аға Бала", "+77057770021")
    b = await _new(client, owner_h, bid, "Іні Бала", "+77057770022",
                   [{"full_name": "Ана", "phone": "+77057770099", "relation": "мама"}])
    # the elder's card number is the mother's: she is added as the younger one's parent → one family cabinet
    r = await client.post(f"/api/students/{b['id']}/guardians", headers=owner_h,
                          json={"full_name": "Ана Бала", "phone": "+77057770021", "relation": "мама"})
    assert r.status_code == 200, r.text
    u = await db.scalar(select(User).where(User.phone == "+77057770021"))
    await db.refresh(u)
    assert u.kind == UserKind.PARENT
    kids = set(await db.scalars(select(StudentGuardian.student_id).where(StudentGuardian.user_id == u.id)))
    assert kids == {a["id"], b["id"]}
    # editing a parent's number to another parent's number links the same cabinet instead of an error
    g = next(x for x in r.json()["guardians"] if x["phone"].endswith("0099"))
    r = await client.patch(f"/api/students/{b['id']}/guardians/{g['id']}", headers=owner_h, json={"phone": "+77057770021"})
    assert r.status_code == 200, r.text
    assert len(r.json()["guardians"]) == 1
