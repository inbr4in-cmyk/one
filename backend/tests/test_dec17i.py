"""«Изменить уровень» (owner 17.12.2026): after the final the methodist moves the group on; history and finished levels."""
from datetime import timedelta

from sqlalchemy import select

from app.models import Group, GroupLevel, GroupMember, Level, Student, Task
from app.services import group_levels
from app.services.clock import today
from tests.conftest import login, make_staff
from tests.test_chats import _world


async def test_level_up_moves_group_keeps_history(db, client, owner_h, tmp_path):
    _, teacher, g, (a, b) = await _world(db, client, owner_h)
    ele = g["level_id"]
    nxt = await db.scalar(select(Level.id).where(Level.id != ele, Level.track == "adults").order_by(Level.id.desc()).limit(1))
    on = today() + timedelta(days=1)
    th = await login(client, teacher.phone)
    assert (await client.post(f"/api/groups/{g['id']}/level-up", headers=th, json={"level_id": nxt, "on": on.isoformat()})).status_code == 403
    r = await client.post(f"/api/groups/{g['id']}/level-up", headers=owner_h, json={"level_id": nxt, "on": on.isoformat(), "remove": [b["id"]]})
    assert r.status_code == 200, r.text
    assert r.json()["removed"] == 1 and r.json()["students"] == 1
    grp = await db.get(Group, g["id"])
    await db.refresh(grp)
    assert grp.level_id == nxt
    hist = (await client.get(f"/api/groups/{g['id']}/levels", headers=owner_h)).json()["items"]
    assert [h["level_id"] for h in hist] == [ele, nxt] and hist[0]["finished_on"] == today().isoformat() and hist[0]["students"] == 2
    assert (await db.get(Student, a["id"])).level_id == nxt
    left = await db.scalar(select(GroupMember.left_on).where(GroupMember.group_id == g["id"], GroupMember.student_id == b["id"]))
    assert left == on
    done = (await client.get(f"/api/students/{a['id']}/levels", headers=owner_h)).json()
    assert len(done) == 1 and done[0]["level_id"] == ele and done[0]["certificate_id"] is None


async def test_methodist_task_and_backfill_file(db, client, owner_h, tmp_path, capsys):
    _, _, g, _ = await _world(db, client, owner_h)
    grp = await db.get(Group, g["id"])
    lv = await db.get(Level, grp.level_id)
    nxt = await db.scalar(select(Level).where(Level.id != lv.id, Level.track == "adults").order_by(Level.id.desc()).limit(1))
    assert await group_levels.ask_methodist(db, grp, lv.name) == 1 and await group_levels.ask_methodist(db, grp, lv.name) == 0
    gname, lid, lname, nid, nname = grp.name, lv.id, lv.name, nxt.id, nxt.name
    # the level was already rewritten by hand: the file writes the history only
    grp.level_id = nid
    await db.commit()
    f = tmp_path / "list.txt"
    f.write_text(f"{gname};{lname};{nname};{today():%d.%m.%Y}\nНет такой;{lname};{nname};01.12.2026\n", encoding="utf-8")
    await group_levels.backfill(db, str(f), False)
    out = capsys.readouterr().out
    assert "уже " + nname in out and "нет группы" in out and "preview" in out
    assert not list(await db.scalars(select(GroupLevel)))
    await group_levels.backfill(db, str(f), True)
    rows = list(await db.scalars(select(GroupLevel).order_by(GroupLevel.id)))
    assert [(r.level_id, r.finished_on) for r in rows] == [(lid, today() - timedelta(days=1)), (nid, None)]
    await group_levels.backfill(db, str(f), True)
    assert "уже записано" in capsys.readouterr().out
    task = await db.scalar(select(Task).where(Task.auto_kind == "level_up"))
    assert task.status == "done"
    _ = make_staff
