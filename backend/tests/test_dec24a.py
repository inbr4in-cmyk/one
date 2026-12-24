"""Owner, 24.12.2026: Meta Conversions API — leads, trial bookings, trial visits and first payments go to Meta once,
phones and names hashed; the settings are the owner's, the token kept encrypted and never shown back."""
import json
from datetime import timedelta

from sqlalchemy import select

from app.models import AuditLog, CapiEvent, ExternalContact, Lead, Payment, Setting
from app.modules import capi as capi_mod
from app.services import capi
from app.services import crm as crm_svc
from app.services.clock import now
from tests.conftest import branch_id, login, make_staff
from tests.test_core_learning import YANGI, _student

TOKEN = "EAAtesttoken" + "x" * 40 + "WXYZ"


class _R:
    def __init__(self, code, body):
        self.status_code, self._b, self.content = code, body, b"1"

    def json(self):
        return self._b


class FakeClient:
    """httpx.AsyncClient for the token check: the right token reads the dataset, any other is refused."""

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url, params=None, headers=None):
        ok = headers and headers.get("Authorization") == f"Bearer {TOKEN}" and url.endswith("/123456789")
        return _R(200 if ok else 400, {"id": "123456789"} if ok else {"error": {"message": "bad"}})


async def test_settings_owner_only_token_sealed(db, client, owner_h, monkeypatch):
    monkeypatch.setattr(capi_mod.httpx, "AsyncClient", FakeClient)
    st = (await client.get("/api/capi", headers=owner_h)).json()
    assert st["token"]["set"] is False and st["config"]["enabled"] is False
    assert (await client.put("/api/capi/settings", headers=owner_h, json={"enabled": True, "dataset_id": "123456789"})).status_code == 400
    assert (await client.put("/api/capi/settings", headers=owner_h, json={"dataset_id": "abc"})).status_code == 400
    assert (await client.put("/api/capi/settings", headers=owner_h, json={"dataset_id": "123456789", "test_code": "TEST123"})).status_code == 200
    assert (await client.put("/api/capi/token", headers=owner_h, json={"token": "EAAwrong" + "y" * 40})).status_code == 400
    r = await client.put("/api/capi/token", headers=owner_h, json={"token": TOKEN})
    assert r.status_code == 200 and r.json()["token"] == {"set": True, "tail": "WXYZ"}
    row = await db.scalar(select(Setting).where(Setting.key == "capi_token"))
    assert TOKEN not in str(row.value) and await capi.token(db) == TOKEN
    r = await client.put("/api/capi/settings", headers=owner_h, json={"enabled": True, "dataset_id": "123456789", "test_code": "TEST123"})
    assert r.status_code == 200 and r.json()["config"]["enabled"] is True and r.json()["since"]
    audits = list(await db.scalars(select(AuditLog).where(AuditLog.action.like("capi.%"))))
    assert audits and all(TOKEN not in str(a.after) for a in audits)
    allset = (await client.get("/api/settings", headers=owner_h)).json()
    assert "capi_token" not in allset
    await make_staff(db, "branch_admin", [YANGI], "+77015570001")
    h = await login(client, "+77015570001")
    assert (await client.get("/api/capi", headers=h)).status_code == 403
    assert (await client.put("/api/capi/token", headers=h, json={"token": TOKEN})).status_code == 403
    r = await client.delete("/api/capi/token", headers=owner_h)
    assert r.json()["token"]["set"] is False and r.json()["config"]["enabled"] is False


async def test_events_sent_once_hashed(db, client, owner_h, monkeypatch):
    sent = []

    async def fake_post(dataset, tok, events, test_code):
        sent.append((dataset, tok, events, test_code))
        return True, ""

    monkeypatch.setattr(capi, "_post", fake_post)
    bid = await branch_id(db, YANGI)
    # a lead before the switch-on, older than Meta takes: never sent
    r = await client.post("/api/crm/leads", headers=owner_h, json={"full_name": "Старый Лид", "phone": "+77015570090", "branch_id": bid})
    old = await db.get(Lead, r.json()["id"])
    old.created_at = now() - timedelta(days=10)
    await capi.set_token(db, TOKEN, None)
    await capi.save_config(db, {"enabled": True, "dataset_id": "123456789"}, None)
    await db.commit()
    assert (await capi.tick(db)) == {"added": 0, "sent": 0, "errors": 0}

    r = await client.post("/api/crm/leads", headers=owner_h, json={"full_name": "Иванова Анна", "phone": "8 701 557 00 10", "branch_id": bid})
    lead = await db.get(Lead, r.json()["id"])
    out = await capi.tick(db)
    await db.commit()
    assert out == {"added": 1, "sent": 1, "errors": 0}
    ds, tok, evs, code = sent[-1]
    ev = evs[0]
    assert ds == "123456789" and tok == TOKEN and code is None
    assert ev["event_name"] == "Lead" and ev["event_id"] == f"oe-lead-{lead.id}" and ev["action_source"] == "system_generated"
    assert ev["user_data"]["ph"] == [capi.sha("77015570010")] and ev["user_data"]["fn"] == [capi.sha("анна")]
    assert "77015570010" not in json.dumps(ev) and "Анна" not in json.dumps(ev)

    # trial booked, trial attended, first payment
    for code_ in ("trial_booked", "trial_done"):
        await crm_svc.move(db, lead, await crm_svc.stage_by_code(db, "main", code_), None)
    s = await _student(db, client, owner_h, bid, "Иванова Анна", "+77015570011")
    lead.student_id = s["id"]
    from app.models import User
    uid = await db.scalar(select(User.id).order_by(User.id))
    p = Payment(student_id=s["id"], branch_id=bid, amount=33500, lessons=12, lesson_price=2791, method="kaspi",
                received_by=uid, paid_at=now(), is_first=True, category="course")
    db.add(p)
    await db.commit()
    out = await capi.tick(db)
    await db.commit()
    assert out["sent"] == 3
    names = [x[2][0]["event_name"] for x in sent[-3:]]
    assert names == ["Schedule", "TrialAttended", "Purchase"]
    buy = sent[-1][2][0]
    assert buy["custom_data"]["value"] == 33500 and buy["custom_data"]["currency"] == "KZT"
    # nothing twice
    assert (await capi.tick(db)) == {"added": 0, "sent": 0, "errors": 0}
    assert await db.scalar(select(CapiEvent.id).where(CapiEvent.ref_id == old.id, CapiEvent.kind == "lead")) is None


async def test_instagram_ids_and_errors_retry(db, client, owner_h, monkeypatch):
    calls = []

    async def fake_post(dataset, tok, events, test_code):
        calls.append(events[0])
        return False, "Invalid parameter"

    monkeypatch.setattr(capi, "_post", fake_post)
    monkeypatch.setattr(capi.get_settings(), "ig_page_id", "17841400000000000")
    bid = await branch_id(db, YANGI)
    r = await client.post("/api/crm/leads", headers=owner_h, json={"full_name": "@client", "phone": "+77015570020", "branch_id": bid})
    db.add(ExternalContact(channel="instagram", external_id="IGSID123", lead_id=r.json()["id"]))
    await capi.set_token(db, TOKEN, None)
    await capi.save_config(db, {"enabled": True, "dataset_id": "123456789"}, None)
    await db.commit()
    out = await capi.tick(db)
    await db.commit()
    assert out["errors"] == 1
    # first with the chat's Instagram ids, then once more by phone only
    assert calls[0]["action_source"] == "business_messaging" and calls[0]["user_data"]["ig_sid"] == "IGSID123"
    assert calls[1]["action_source"] == "system_generated" and "ig_sid" not in calls[1]["user_data"]
    row = await db.scalar(select(CapiEvent))
    assert row.status == "error" and row.error == "Invalid parameter" and row.tries == 1
    # not again at once; «Повторить» lets it go now
    assert (await capi.tick(db))["errors"] == 0
    st = (await client.post("/api/capi/retry", headers=owner_h)).json()
    assert st["retried"] == 1 and st["recent"][0]["status"] == "pending"


async def test_check_uses_test_code(db, client, owner_h, monkeypatch):
    got = {}

    async def fake_post(dataset, tok, events, test_code):
        got.update(code=test_code, name=events[0]["event_name"])
        return True, ""

    monkeypatch.setattr(capi, "_post", fake_post)
    r = await client.post("/api/capi/check", headers=owner_h)
    assert r.json()["ok"] is False
    await capi.set_token(db, TOKEN, None)
    await capi.save_config(db, {"dataset_id": "123456789", "test_code": "TEST777"}, None)
    await db.commit()
    r = await client.post("/api/capi/check", headers=owner_h)
    assert r.json() == {"ok": True, "error": None} and got == {"code": "TEST777", "name": "Lead"}


def test_phone_norm():
    assert capi.norm_phone("8 (701) 557-00-10") == "77015570010"
    assert capi.norm_phone("7015570010") == "77015570010"
    assert capi.norm_phone("+7 701 557 0010") == "77015570010"
    assert capi.norm_phone("123") is None
