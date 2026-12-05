"""«Материалы» (owner, 03.12.2026): folders and files like on a computer. Any staff member opens, creates folders and
uploads; audio, video, PDF and pictures are watched on the site, not downloaded. A file is sent in pieces (videos are
big) and lies in storage_dir/materials, outside the database and its backups."""

import hashlib
import hmac
import os
import secrets
import shutil
import time
from datetime import timedelta

from fastapi import APIRouter, File, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import Field
from sqlalchemy import func, select

from app.core.audit import write_audit
from app.core.config import get_settings
from app.core.deps import DB, Actor, require_staff
from app.core.errors import bad_request, conflict, forbidden, not_found
from app.core.ratelimit import hit
from app.core.schemas import In
from app.models import LibraryFile, LibraryFolder, User
from app.services.clock import now

router = APIRouter(tags=["library"])

MAX_FILE = 2 * 1024 ** 3
PIECE = 8 * 1024 * 1024  # under nginx's request limit
MAX_PIECE = 20 * 1024 * 1024
KEEP_FREE = 3 * 1024 ** 3  # the server's disk is shared with the database
LINK_TTL = 6 * 3600
# what is shown on the site, and how
KINDS = {"mp3": "audio", "m4a": "audio", "wav": "audio", "ogg": "audio", "mp4": "video", "m4v": "video", "webm": "video",
         "pdf": "pdf", "jpg": "image", "jpeg": "image", "png": "image", "webp": "image", "gif": "image",
         "doc": "doc", "docx": "doc", "xls": "doc", "xlsx": "doc", "ppt": "doc", "pptx": "doc", "txt": "doc"}
MIME = {"mp3": "audio/mpeg", "m4a": "audio/mp4", "wav": "audio/wav", "ogg": "audio/ogg", "mp4": "video/mp4", "m4v": "video/mp4",
        "webm": "video/webm", "pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
        "webp": "image/webp", "gif": "image/gif", "txt": "text/plain; charset=utf-8"}
# the first bytes must be what the extension says; an executable renamed to .mp4 is refused
MAGIC: dict[str, list[tuple[int, bytes]]] = {
    "mp3": [(0, b"ID3"), (0, b"\xff\xfb"), (0, b"\xff\xf3"), (0, b"\xff\xf2"), (0, b"\xff\xfa")], "m4a": [(4, b"ftyp")],
    "mp4": [(4, b"ftyp")], "m4v": [(4, b"ftyp")], "wav": [(0, b"RIFF")], "ogg": [(0, b"OggS")], "webm": [(0, b"\x1a\x45\xdf\xa3")],
    "pdf": [(0, b"%PDF-")], "jpg": [(0, b"\xff\xd8\xff")], "jpeg": [(0, b"\xff\xd8\xff")], "png": [(0, b"\x89PNG\r\n\x1a\n")],
    "gif": [(0, b"GIF8")], "webp": [(0, b"RIFF")], "docx": [(0, b"PK\x03\x04")], "xlsx": [(0, b"PK\x03\x04")], "pptx": [(0, b"PK\x03\x04")],
    "doc": [(0, b"\xd0\xcf\x11\xe0")], "xls": [(0, b"\xd0\xcf\x11\xe0")], "ppt": [(0, b"\xd0\xcf\x11\xe0")],
}


def root() -> str:
    path = os.path.join(get_settings().storage_dir, "materials")
    os.makedirs(path, exist_ok=True)
    return path


def _path(f: LibraryFile) -> str:
    return os.path.join(root(), f.key)


def _clean(name: str, limit: int) -> str:
    name = " ".join("".join(ch for ch in name if ch.isprintable() and ch not in '\\/:*?"<>|').split()).strip(" .")
    if not name:
        raise bad_request("Введите название")
    return name[:limit]


def _sig(file_id: int, exp: int) -> str:
    return hmac.new(get_settings().jwt_secret.encode(), f"library:{file_id}:{exp}".encode(), hashlib.sha256).hexdigest()[:32]


def _url(f: LibraryFile) -> str:
    exp = int(time.time()) + LINK_TTL
    return f"/api/library/files/{f.id}/content?exp={exp}&sig={_sig(f.id, exp)}"


def _admin(actor: Actor) -> bool:
    return actor.can("students", "archive")


async def _folder(db: DB, folder_id: int | None) -> LibraryFolder | None:
    if folder_id is None:
        return None
    f = await db.get(LibraryFolder, folder_id)
    if f is None or f.archived_at is not None:
        raise not_found("Папка")
    return f


async def _trail(db: DB, f: LibraryFolder | None) -> list[dict]:
    out = []
    while f is not None and len(out) < 30:
        out.append({"id": f.id, "name": f.name})
        f = await db.get(LibraryFolder, f.parent_id) if f.parent_id else None
    return out[::-1]


def _file_out(f: LibraryFile, users: dict, actor: Actor) -> dict:
    return {"id": f.id, "name": f.name, "ext": f.ext, "kind": KINDS.get(f.ext, "doc"), "size": f.size, "url": _url(f),
            "by": users.get(f.created_by), "created_at": f.created_at, "mine": f.created_by == actor.id or _admin(actor)}


@router.get("/library")
async def listing(db: DB, actor: Actor = require_staff(), folder_id: int | None = Query(None, ge=1), q: str | None = Query(None, max_length=80)) -> dict:
    """One folder: its path, sub-folders and files. `q` searches the names in every folder."""
    here = await _folder(db, folder_id)
    users = dict((await db.execute(select(User.id, User.full_name))).all())
    fq = select(LibraryFolder).where(LibraryFolder.archived_at.is_(None))
    xq = select(LibraryFile).where(LibraryFile.archived_at.is_(None), LibraryFile.ready.is_(True))
    if q and q.strip():
        like = f"%{q.strip().replace('%', '').replace('_', '')}%"
        fq, xq = fq.where(LibraryFolder.name.ilike(like)).limit(100), xq.where(LibraryFile.name.ilike(like)).limit(300)
    else:
        fq = fq.where(LibraryFolder.parent_id == folder_id if folder_id else LibraryFolder.parent_id.is_(None))
        xq = xq.where(LibraryFile.folder_id == folder_id if folder_id else LibraryFile.folder_id.is_(None))
    folders = list(await db.scalars(fq.order_by(func.lower(LibraryFolder.name))))
    files = list(await db.scalars(xq.order_by(func.lower(LibraryFile.name))))
    ids = [f.id for f in folders] or [-1]
    n_files = dict((await db.execute(select(LibraryFile.folder_id, func.count()).where(
        LibraryFile.folder_id.in_(ids), LibraryFile.archived_at.is_(None), LibraryFile.ready.is_(True)).group_by(LibraryFile.folder_id))).all())
    n_sub = dict((await db.execute(select(LibraryFolder.parent_id, func.count()).where(
        LibraryFolder.parent_id.in_(ids), LibraryFolder.archived_at.is_(None)).group_by(LibraryFolder.parent_id))).all())
    return {"path": await _trail(db, here), "can_manage": _admin(actor), "piece": PIECE, "max_size": MAX_FILE, "exts": sorted(KINDS),
            "folders": [{"id": f.id, "name": f.name, "parent_id": f.parent_id, "items": n_files.get(f.id, 0) + n_sub.get(f.id, 0),
                         "mine": f.created_by == actor.id or _admin(actor)} for f in folders],
            "files": [_file_out(f, users, actor) for f in files]}


class FolderIn(In):
    parent_id: int | None = Field(None, ge=1)
    name: str = Field(min_length=1, max_length=200)


@router.post("/library/folders", status_code=201)
async def make_folder(body: FolderIn, db: DB, actor: Actor = require_staff()) -> dict:
    """«Создать папку». A folder of this name that is already here is returned as it is (a whole folder is uploaded
    from the computer piece by piece and asks for its sub-folders again and again)."""
    parent = await _folder(db, body.parent_id)
    if len(await _trail(db, parent)) >= 12:
        raise bad_request("Слишком глубокая вложенность папок")
    name = _clean(body.name, 120)
    same = await db.scalar(select(LibraryFolder).where(
        LibraryFolder.archived_at.is_(None), func.lower(LibraryFolder.name) == name.lower(),
        LibraryFolder.parent_id == body.parent_id if body.parent_id else LibraryFolder.parent_id.is_(None)))
    if same is None:
        same = LibraryFolder(parent_id=body.parent_id, name=name, created_by=actor.id)
        db.add(same)
        await db.commit()
    return {"id": same.id, "name": same.name, "parent_id": same.parent_id}


class RenameIn(In):
    name: str = Field(min_length=1, max_length=200)


def _own(actor: Actor, created_by: int | None) -> None:
    if created_by != actor.id and not _admin(actor):
        raise forbidden("Изменить может тот, кто загрузил, или администратор")


@router.patch("/library/folders/{folder_id}")
async def rename_folder(folder_id: int, body: RenameIn, db: DB, actor: Actor = require_staff()) -> dict:
    f = await _folder(db, folder_id)
    _own(actor, f.created_by)
    f.name = _clean(body.name, 120)
    await db.commit()
    return {"id": f.id, "name": f.name}


@router.delete("/library/folders/{folder_id}", status_code=204)
async def delete_folder(folder_id: int, db: DB, actor: Actor = require_staff()) -> None:
    """Only an empty folder: nothing disappears together with it by mistake."""
    f = await _folder(db, folder_id)
    _own(actor, f.created_by)
    busy = await db.scalar(select(LibraryFile.id).where(LibraryFile.folder_id == f.id, LibraryFile.archived_at.is_(None)).limit(1)) or \
        await db.scalar(select(LibraryFolder.id).where(LibraryFolder.parent_id == f.id, LibraryFolder.archived_at.is_(None)).limit(1))
    if busy:
        raise conflict("В папке есть файлы. Сначала удалите или перенесите их")
    f.archived_at = now()
    await write_audit(db, actor_id=actor.id, action="library.folder_delete", entity="library_folder", entity_id=f.id, ip=actor.ip, after={"name": f.name})
    await db.commit()


# ---------- upload: the file comes in pieces ----------
class UploadIn(In):
    folder_id: int | None = Field(None, ge=1)
    name: str = Field(min_length=1, max_length=255)
    size: int = Field(ge=1, le=MAX_FILE)


@router.post("/library/uploads", status_code=201)
async def begin_upload(body: UploadIn, db: DB, actor: Actor = require_staff()) -> dict:
    await hit(f"library-up:{actor.id}", 3000, 3600)
    await _folder(db, body.folder_id)
    name = _clean(body.name, 200)
    ext = os.path.splitext(name)[1].lower().lstrip(".")
    if ext not in KINDS:
        raise bad_request("Этот тип файла нельзя загрузить")
    if shutil.disk_usage(root()).free - body.size < KEEP_FREE:
        raise bad_request("На сервере мало места. Напишите администратору")
    f = LibraryFile(folder_id=body.folder_id, name=name, ext=ext, size=body.size, received=0, ready=False,
                    key=f"{secrets.token_urlsafe(18)}.{ext}", created_by=actor.id)
    db.add(f)
    await db.commit()
    return {"id": f.id, "piece": PIECE}


@router.put("/library/uploads/{file_id}")
async def send_piece(file_id: int, db: DB, actor: Actor = require_staff(), offset: int = Query(ge=0), file: UploadFile = File(...)) -> dict:
    """The next piece of the file, in order. The answer says how much has arrived, so a broken upload goes on."""
    f = await db.scalar(select(LibraryFile).where(LibraryFile.id == file_id, LibraryFile.archived_at.is_(None)).with_for_update())
    if f is None or f.created_by != actor.id or f.ready:
        raise not_found("Загрузка")
    if offset != f.received:
        return {"received": f.received, "ready": False}
    data = await file.read(MAX_PIECE + 1)
    if not data or len(data) > MAX_PIECE or f.received + len(data) > f.size:
        raise bad_request("Часть файла не принята")
    if f.received == 0:
        sigs = MAGIC.get(f.ext)
        if sigs and not any(data[o:o + len(s)] == s for o, s in sigs):
            await db.delete(f)
            await db.commit()
            raise bad_request("Содержимое файла не совпадает с его типом")
        if f.ext == "txt" and b"\x00" in data:
            await db.delete(f)
            await db.commit()
            raise bad_request("Содержимое файла не совпадает с его типом")
    with open(_path(f), "ab" if f.received else "wb") as out:
        out.write(data)
    f.received += len(data)
    if f.received == f.size:
        f.ready = True
    await db.commit()
    return {"received": f.received, "ready": f.ready}


@router.get("/library/files/{file_id}/content")
async def content(file_id: int, db: DB, exp: int = Query(ge=0, le=2**62), sig: str = Query(max_length=64)) -> FileResponse:
    """The file itself by a signed link that lives a few hours: a player cannot send the access token. Audio, video,
    PDF and pictures open on the page; office documents are saved."""
    if exp < time.time() or not hmac.compare_digest(_sig(file_id, exp), sig):
        raise forbidden("Ссылка устарела")
    f = await db.get(LibraryFile, file_id)
    if f is None or f.archived_at is not None or not f.ready or not os.path.isfile(_path(f)):
        raise not_found("Файл")
    inline = KINDS.get(f.ext) in ("audio", "video", "pdf", "image")
    return FileResponse(_path(f), media_type=MIME.get(f.ext, "application/octet-stream"), filename=f.name,
                        content_disposition_type="inline" if inline else "attachment",
                        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})


class FilePatch(In):
    name: str | None = Field(None, min_length=1, max_length=255)
    folder_id: int | None = Field(None, ge=0)  # 0: to the top


@router.patch("/library/files/{file_id}")
async def patch_file(file_id: int, body: FilePatch, db: DB, actor: Actor = require_staff()) -> dict:
    f = await db.get(LibraryFile, file_id)
    if f is None or f.archived_at is not None or not f.ready:
        raise not_found("Файл")
    _own(actor, f.created_by)
    if body.name is not None:
        name = _clean(body.name, 200)
        f.name = name if name.lower().endswith(f".{f.ext}") else f"{name[:190]}.{f.ext}"
    if body.folder_id is not None:
        await _folder(db, body.folder_id or None)
        f.folder_id = body.folder_id or None
    await db.commit()
    users = dict((await db.execute(select(User.id, User.full_name))).all())
    return _file_out(f, users, actor)


@router.delete("/library/files/{file_id}", status_code=204)
async def delete_file(file_id: int, db: DB, actor: Actor = require_staff()) -> None:
    """The file leaves the list at once and its bytes leave the disk a month later (jobs.nightly)."""
    f = await db.get(LibraryFile, file_id)
    if f is None or f.archived_at is not None:
        raise not_found("Файл")
    _own(actor, f.created_by)
    f.archived_at = now()
    await write_audit(db, actor_id=actor.id, action="library.file_delete", entity="library_file", entity_id=f.id, ip=actor.ip,
                      after={"name": f.name, "size": f.size})
    await db.commit()


async def sweep(db: DB) -> dict:
    """Nightly: uploads that never finished (a day old) and files deleted a month ago free the disk."""
    at = now()
    gone = 0
    stale = list(await db.scalars(select(LibraryFile).where(LibraryFile.ready.is_(False), LibraryFile.created_at < at - timedelta(days=1))))
    old = list(await db.scalars(select(LibraryFile).where(LibraryFile.archived_at.is_not(None), LibraryFile.archived_at < at - timedelta(days=30),
                                                          LibraryFile.size > 0)))
    for f in stale + old:
        try:
            os.remove(_path(f))
        except OSError:
            pass
        gone += 1
        if f.ready:
            f.size = 0  # the row stays as the trace of what was there
        else:
            await db.delete(f)
    await db.commit()
    return {"removed": gone}
