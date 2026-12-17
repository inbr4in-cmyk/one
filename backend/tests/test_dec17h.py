"""ТЗ SMM v5 (owner 17.12.2026): the 20:00 task for the SMM / videographer, rules of the manual marks."""
from datetime import timedelta

from sqlalchemy import select

from app.models import ContentPlanItem, Task, TaskAssignee
from app.modules import content_plan
from app.services.clock import now, today
from tests.conftest import login, make_staff


def _item(d, fmt, code, t="10:00", status="planned"):
    return ContentPlanItem(week_start=d - timedelta(days=d.weekday()), day=d, time_text=t, account="@1eng.kz", format=fmt,
                           qty=1, code=code, topic=f"Тема {code}", status=status)


async def test_evening_task_lists_only_unmarked_lines(db):
    smm = await make_staff(db, "smm", ["Янги шахар"], "+77020001701", "SMM Дана")
    d = today() if today().weekday() != 6 else today() - timedelta(days=1)
    db.add_all([_item(d, "Reels", "G1"), _item(d, "Сторис", "С-1", "21:00"), _item(d, "Пост", "P1", status="published"),
                _item(d, "Съёмка", "I-съёмка")])
    await db.commit()
    out = await content_plan.evening_check(db, d)
    assert out == {"smm": 2, "video": "нет сотрудника"}
    t = await db.scalar(select(Task).where(Task.auto_kind == "content"))
    assert "G1" in t.description and "С-1" in t.description and "P1" not in t.description
    assert await db.scalar(select(TaskAssignee.user_id).where(TaskAssignee.task_id == t.id)) == smm.id
    for i in await db.scalars(select(ContentPlanItem).where(ContentPlanItem.day == d)):
        i.status = "missed"
    await db.commit()
    assert await content_plan.evening_check(db, d) == {"smm": 0, "video": 0}


async def test_published_needs_time_link_and_stories_count(client, db):
    smm = await make_staff(db, "smm", ["Янги шахар"], "+77020001702", "SMM Дана")
    late = (now() + timedelta(hours=2)).astimezone().strftime("%H:%M")
    d = today()
    it = [_item(d - timedelta(days=1), "Сторис", "С-1"), _item(d + timedelta(days=1), "Reels", "G9"),
          _item(d - timedelta(days=1), "Карусель", "K1"), _item(d - timedelta(days=1), "Съёмка", "S1")]
    db.add_all(it)
    await db.commit()
    h = await login(client, smm.phone)
    url = "/api/content-plan/items/{}"
    p = lambda i, body: client.patch(url.format(i.id), headers=h, json=body)  # noqa: E731
    assert (await p(it[0], {"status": "published", "link": "https://www.instagram.com/stories/1eng.kz/1"})).status_code == 400
    assert (await p(it[0], {"status": "published", "done_qty": 5, "link": "https://www.instagram.com/stories/1eng.kz/1"})).status_code == 200
    r = await p(it[1], {"status": "published", "link": "https://www.instagram.com/reel/X/"})
    assert r.status_code == 400 and "рано" in r.json()["detail"]
    assert (await p(it[2], {"status": "published", "link": "https://www.instagram.com/reel/X/"})).status_code == 400
    assert (await p(it[2], {"status": "published", "link": "https://www.instagram.com/p/X/"})).status_code == 200
    assert (await p(it[3], {"status": "published"})).status_code == 200
    assert (await p(it[2], {"status": "missed"})).status_code == 400
    assert (await p(it[2], {"status": "missed", "note": "Не успели"})).status_code == 200
    assert late


async def test_no_final_bonus_for_family_and_friends(db):
    from app.models import Level
    from app.modules.assessment.router import no_final_bonus

    ff = Level(name="FF3", code="ff3_t", lesson_price=0)
    beg = Level(name="Beginner", code="beg_t", lesson_price=0)
    db.add_all([ff, beg])
    await db.flush()
    assert await no_final_bonus(db, ff.id) is True and await no_final_bonus(db, beg.id) is False
