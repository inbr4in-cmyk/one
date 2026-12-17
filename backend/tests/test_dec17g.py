"""Owner, 17.12.2026: a targetologist sees only his own tasks and notices, and the leads plan of the week."""
from datetime import timedelta

from sqlalchemy import select

from app.models import Role, RolePermission, Task, TaskAssignee
from app.models.identity import UserRole
from app.services.clock import now
from tests.conftest import branch_id, login, make_staff

YANGI = "Янги шахар"


async def test_targetologist_own_tasks_notices_and_leads_plan(client, db):
    role = Role(code="role_tg_test", name="Таргетолог", is_system=False, coin_limit=0)
    db.add(role)
    await db.flush()
    db.add(RolePermission(role_id=role.id, module="dashboard", action="view", scope="network"))
    db.add(RolePermission(role_id=role.id, module="tasks", action="view", scope="own"))
    tg = await make_staff(db, "teacher", [YANGI], "+77090001971", "Таргетолог Медеу")
    (await db.scalar(select(UserRole).where(UserRole.user_id == tg.id))).role_id = role.id
    other = await make_staff(db, "branch_admin", [YANGI], "+77090001972", "Админ Айгерим")
    bid = await branch_id(db, YANGI)
    late = now() - timedelta(days=1)
    t1 = Task(title="Чужая задача", creator_id=other.id, branch_id=bid, due_at=late, status="new")
    t2 = Task(title="Своя задача", creator_id=other.id, branch_id=bid, due_at=late, status="new")
    db.add_all([t1, t2])
    await db.flush()
    db.add_all([TaskAssignee(task_id=t1.id, user_id=other.id), TaskAssignee(task_id=t2.id, user_id=tg.id)])
    await db.commit()

    h = await login(client, tg.phone)
    titles = [t["title"] for t in (await client.get("/api/tasks?box=all", headers=h)).json()["items"]]
    assert titles == ["Своя задача"]

    # only his own notices: no leads or inbox
    from app.services.messaging import notify_user, wants
    assert not await wants(db, tg.id, "lead") and not await wants(db, tg.id, "inbox") and await wants(db, tg.id, "task")
    assert await notify_user(db, tg.id, "news", "Новость") and not await notify_user(db, tg.id, "lead_stale", "Лид ждёт")

    # the leads plan of the week, nothing of sales
    tile = (await client.get("/api/plans/tile", headers=h)).json()
    assert tile and all(r["leads_only"] and "sales" not in r and "leads" in r for r in tile)
    assert (await client.get("/api/plans", headers=h)).status_code == 403
