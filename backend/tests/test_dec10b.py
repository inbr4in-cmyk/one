"""Owner, 10.12.2026: reviews of the branches in 2GIS are loaded by a button; a second loading brings only new ones."""
from sqlalchemy import select

from app.models import Branch, GisReview
from app.services import gis_reviews
from tests.conftest import login, make_staff

URL = "https://2gis.kz/shymkent/firm/70000001098644876/tab/reviews?m=69.578354%2C42.325414%2F16"


def test_the_card_number_is_read_from_the_link():
    assert gis_reviews.firm_id(URL) == "70000001098644876"
    assert gis_reviews.firm_id("https://2gis.kz/shymkent/firm/70000001041397561?floor=1") == "70000001041397561"
    assert gis_reviews.firm_id("https://evil.example/2gis.kz/firm/70000001041397561") is None
    assert gis_reviews.firm_id("http://2gis.kz/firm/70000001041397561") is None


def row(i, rating=5, text="Отличная школа", **more):
    return {"id": str(i), "rating": rating, "text": text, "date_created": "2026-11-20T10:00:00+05:00",
            "user": {"name": f"Гость {i}"}, **more}


async def test_reviews_are_loaded_once_each(client, db, owner_h, monkeypatch):
    b = await db.scalar(select(Branch).order_by(Branch.id))
    teacher = await make_staff(db, "teacher", [b.name], "+77015550301", "Учитель")
    th = await login(client, teacher.phone)
    body = {"name": b.name, "gis_url": "https://example.com/firm/1"}
    assert (await client.patch(f"/api/branches/{b.id}", headers=owner_h, json=body)).status_code == 400
    assert (await client.patch(f"/api/branches/{b.id}", headers=owner_h, json=body | {"gis_url": URL})).json()["gis_url"] == URL
    # without the key nothing is asked from 2GIS
    r = await client.post("/api/gis-reviews/sync", headers=owner_h)
    assert r.status_code == 400 and "Ключ" in r.text
    monkeypatch.setattr(gis_reviews, "ready", lambda: True)
    asked, data = [], [row(1), row(2, 2, "Долго ждали"), {"id": "", "rating": 5}, row(9, 7)]

    async def fake(firm):
        asked.append(firm)
        return data

    monkeypatch.setattr(gis_reviews, "fetch", fake)
    assert (await client.post("/api/gis-reviews/sync", headers=th)).status_code == 403
    out = (await client.post("/api/gis-reviews/sync", headers=owner_h)).json()
    assert asked == ["70000001098644876"] and out["added"] == 2 and out["branches"][0]["error"] is None
    # the second press: only the new one comes, an edited one is updated in place
    data[:] = [row(1), row(2, 4, "Исправили, спасибо", date_edited="2026-12-01T09:00:00+05:00"), row(3, 1, "Плохо")]
    out = (await client.post("/api/gis-reviews/sync", headers=owner_h)).json()
    assert out["added"] == 1 and out["branches"][0]["changed"] == 1
    seen = (await client.get("/api/gis-reviews", headers=owner_h)).json()
    assert len(seen["items"]) == 3 and seen["can_load"] and not seen["can_add"]
    two = next(x for x in seen["items"] if x["author"] == "Гость 2")
    assert two["rating"] == 4 and two["body"] == "Исправили, спасибо" and two["status"] == "new"
    assert (await client.get("/api/gis-reviews", headers=th)).status_code == 403
    done = (await client.post(f"/api/gis-reviews/{two['id']}", headers=owner_h,
                              json={"status": "closed", "note": "Позвонили клиенту"})).json()
    assert done["status"] == "closed" and done["note"] == "Позвонили клиенту"
    # the school's notes survive the next loading
    await client.post("/api/gis-reviews/sync", headers=owner_h)
    kept = await db.scalar(select(GisReview).where(GisReview.id == two["id"]))
    await db.refresh(kept)
    assert kept.status == "closed" and kept.note == "Позвонили клиенту"
    assert len(list(await db.scalars(select(GisReview)))) == 3


async def test_a_failing_card_does_not_stop_the_loading(client, db, owner_h, monkeypatch):
    b = await db.scalar(select(Branch).order_by(Branch.id))
    await client.patch(f"/api/branches/{b.id}", headers=owner_h, json={"name": b.name, "gis_url": URL})
    monkeypatch.setattr(gis_reviews, "ready", lambda: True)

    async def down(firm):
        raise gis_reviews.GisError("2ГИС не отвечает, попробуйте позже")

    monkeypatch.setattr(gis_reviews, "fetch", down)
    out = (await client.post("/api/gis-reviews/sync", headers=owner_h)).json()
    assert out["added"] == 0 and out["branches"][0]["error"] == "2ГИС не отвечает, попробуйте позже"


async def test_a_review_is_added_by_hand_once(client, db, owner_h):
    b = await db.scalar(select(Branch).order_by(Branch.id))
    teacher = await make_staff(db, "teacher", [b.name], "+77015550302", "Учитель")
    th = await login(client, teacher.phone)
    body = {"branch_id": b.id, "author": "Айгерим", "rating": 2, "body": "Долго ждали", "posted_on": "2026-12-08"}
    assert (await client.post("/api/gis-reviews", headers=th, json=body)).status_code == 403
    r = await client.post("/api/gis-reviews", headers=owner_h, json=body)
    assert r.status_code == 201 and r.json()["rating"] == 2 and r.json()["status"] == "new"
    assert (await client.post("/api/gis-reviews", headers=owner_h, json=body)).status_code == 409
    assert (await client.post("/api/gis-reviews", headers=owner_h, json=body | {"rating": 6})).status_code in (400, 422)
    assert (await client.post("/api/gis-reviews", headers=owner_h, json=body | {"posted_on": "2999-01-01"})).status_code == 400
    seen = (await client.get("/api/gis-reviews", headers=owner_h)).json()
    assert [x["author"] for x in seen["items"]] == ["Айгерим"] and not seen["can_load"]  # no key: no loading button
