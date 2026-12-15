"""Owner 15.12.2026: voice notes, photos and files in WhatsApp (linked by QR): heard in the inbox and sent in answer."""
import base64

from sqlalchemy import select

from app.models import ExternalMessage
from app.services import files, wa_bridge
from app.services.opus_ogg import NotOpus, webm_to_ogg
from tests.test_nov26 import SECRET, _ev, _on, _post

# half a second of a 440 Hz tone, Opus in WebM, as a browser records it
WEBM = base64.b64decode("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")
OGG = b"OggS" + b"\0" * 60


def test_webm_voice_becomes_ogg_opus():
    ogg = webm_to_ogg(WEBM)
    assert ogg.startswith(b"OggS") and b"OpusHead" in ogg[:80] and b"OpusTags" in ogg
    assert ogg.count(b"OggS") > 10  # one page per packet
    for bad in (b"", b"not a webm", OGG):
        try:
            webm_to_ogg(bad)
            raise AssertionError("must refuse")
        except (NotOpus, IndexError):
            pass


async def test_voice_note_is_heard_and_answered(client, db, owner_h, monkeypatch):
    calls = _on(monkeypatch)
    taken = []

    async def fetch(mid):
        taken.append(mid)
        return OGG if mid == "V1" else b"<html>"
    monkeypatch.setattr(wa_bridge, "fetch_media", fetch)
    h = {"X-Bridge-Secret": SECRET}
    evs = [_ev("in", "T1", "77011117090", "Здравствуйте"),
           _ev("in", "V1", "77011117090", None, kind="audio", media={"mime": "audio/ogg", "size": 64, "voice": True}),
           _ev("in", "V2", "77011117090", None, kind="image", media={"mime": "image/jpeg", "size": 6})]
    assert (await _post(client, evs, **h)).status_code == 200
    assert taken == ["V1", "V2"]
    v1 = await db.scalar(select(ExternalMessage).where(ExternalMessage.external_message_id == "wab:V1"))
    v2 = await db.scalar(select(ExternalMessage).where(ExternalMessage.external_message_id == "wab:V2"))
    assert v1.media_url.startswith("f:") and files.path_of(v1.media_url[2:])
    assert v2.media_url is None  # the bytes are not a JPEG: not kept
    conv = (await client.get("/api/inbox/conversations", headers=owner_h)).json()[0]
    msgs = (await client.get(f"/api/inbox/conversations/{conv['id']}/messages", headers=owner_h)).json()
    voice = [m for m in msgs if m["kind"] == "audio"][0]
    assert voice["media_url"].startswith("/api/files/") and "sig=" in voice["media_url"]
    assert (await client.get(voice["media_url"])).content == OGG

    sent = []

    async def send_file(chat, kind, mime, data, line=0, name=None, caption=None):
        sent.append((chat, kind, mime, data[:4], name))
        return wa_bridge.SendResult(True, external_id=f"OUTV{len(sent)}")
    monkeypatch.setattr(wa_bridge, "send_file", send_file)
    url = f"/api/inbox/conversations/{conv['id']}/file"
    r = await client.post(url, headers=owner_h, files={"file": ("voice.webm", WEBM, "audio/webm")}, data={"voice": "true"})
    assert r.status_code == 201, r.text
    assert sent[-1][:4] == ("77011117090", "voice", "audio/ogg", b"OggS")
    out = r.json()
    assert out["kind"] == "audio" and out["direction"] == "out" and out["media_url"].startswith("/api/files/")
    r = await client.post(url, headers=owner_h, files={"file": ("a.pdf", b"%PDF-1.4 test", "application/pdf")}, data={"caption": "Прайс"})
    assert r.status_code == 201, r.text
    assert sent[-1][1] == "document" and r.json()["text"] == "Прайс"
    r = await client.post(url, headers=owner_h, files={"file": ("x.exe", b"MZ....", "application/x-msdownload")})
    assert r.status_code == 400
    assert not [c for c in calls if c[1] == "/send"]
