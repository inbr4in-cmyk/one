"""Creatives in «Реклама» (owner's ТЗ 26.12.2026, an addition to the targetologist's report of 20.12).

A creative has a short code «К3-2812» (number in the week + the week's Monday), written in the ad's ready greeting after
the campaign's code: «(Я1-К3-2812)». Latin and Cyrillic К / С are the same letter. The code in the client's first message
gives the lead its creative (the campaign's code keeps working as before). An ad in Meta is tied to one creative, by hand
or by its name holding the code. Nothing is ever changed in the ad account."""
import re
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdAdInsight, AdCreative, AdCreativeAd, AdInsight, Lead
from app.services.clock import at_local, local, now, today

STATUSES = ("draft", "review", "approved", "rejected")
DECISIONS = ("extend", "off", "banner", "few")
UNSURE = ("[уточнить", "[директормен нақтылау")
IDLE_DAYS = 3
_LAT = str.maketrans({"k": "к", "c": "с", "K": "к", "C": "с"})
CODE_RX = re.compile(r"(?<![0-9a-zа-яё])к\s?(\d{1,2})\s?[-_–—.]?\s?(\d{4})(?!\d)")


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def make_code(num: int, week: date) -> str:
    return f"К{num}-{week:%d%m}"


def code_key(code: str | None) -> str | None:
    """«K3_2812», «к3-2812», «(С1-К3-2812)» → «к3-2812»; None when there is no creative's code."""
    m = CODE_RX.search((code or "").translate(_LAT).lower())
    return f"к{int(m.group(1))}-{m.group(2)}" if m else None


def codes_in(text: str | None) -> list[str]:
    t = (text or "").translate(_LAT).lower()
    return [f"к{int(a)}-{b}" for a, b in CODE_RX.findall(t)]


def unsure(c: AdCreative) -> bool:
    return any(u in (getattr(c, f) or "").lower() for f in ("hook", "text_ru", "text_kk") for u in UNSURE)


def has_banner(c: AdCreative) -> bool:
    return bool(c.banner_key or c.banner_url)


async def by_code(db: AsyncSession, key: str | None) -> AdCreative | None:
    if not key:
        return None
    for c in await db.scalars(select(AdCreative).where(AdCreative.archived_at.is_(None))):
        if code_key(c.code) == key:
            return c
    return None


async def attach(db: AsyncSession, lead: Lead, text: str | None) -> None:
    """A new lead: its creative by the code in the first message. Only the campaign's code: no creative («не определён»)."""
    if lead.ad_creative_id:
        return
    for key in codes_in(text):
        c = await by_code(db, key)
        if c is not None:
            lead.ad_creative_id, lead.ad_creative_how = c.id, "code"
            return


async def ads(db: AsyncSession, on: date | None = None) -> list[dict]:
    """Every ad Meta showed (from the hourly reading): its latest name, group, campaign, last day with spend, 30 days'
    spend and its creative."""
    on = on or today()
    rows = (await db.execute(select(AdAdInsight.ad_id, func.max(AdAdInsight.day).filter(AdAdInsight.spend > 0),
                                    func.coalesce(func.sum(AdAdInsight.spend).filter(AdAdInsight.day >= on - timedelta(days=29)), 0))
                             .group_by(AdAdInsight.ad_id))).all()
    names = {a: (n, s, c) for a, n, s, c in (await db.execute(
        select(AdAdInsight.ad_id, AdAdInsight.ad_name, AdAdInsight.adset_name, AdAdInsight.campaign_id)
        .distinct(AdAdInsight.ad_id).order_by(AdAdInsight.ad_id, AdAdInsight.day.desc()))).all()}
    camps = {cid: name for cid, name in (await db.execute(
        select(AdInsight.campaign_id, AdInsight.campaign_name).distinct(AdInsight.campaign_id)
        .order_by(AdInsight.campaign_id, AdInsight.day.desc()))).all()}
    links = {x.ad_id: x for x in await db.scalars(select(AdCreativeAd))}
    out = []
    for aid, last, spend30 in rows:
        n, s, c = names.get(aid, ("", "", ""))
        link = links.get(aid)
        out.append({"ad_id": aid, "name": n, "adset": s, "campaign_id": c, "campaign": camps.get(c) or c, "last_spend": last,
                    "spend30": float(spend30 or 0), "creative_id": link.creative_id if link else None, "how": link.how if link else None,
                    "running": bool(last and last >= on - timedelta(days=IDLE_DAYS - 1))})
    return sorted(out, key=lambda x: (x["campaign"], x["adset"], x["name"]))


async def autolink(db: AsyncSession) -> int:
    """An ad named with an approved creative's code is tied to it by itself (the targetologist names ads by the code)."""
    creatives = {code_key(c.code): c for c in await db.scalars(select(AdCreative).where(
        AdCreative.archived_at.is_(None), AdCreative.status == "approved"))}
    if not creatives:
        return 0
    n = 0
    for a in await ads(db):
        if a["creative_id"]:
            continue
        for key in codes_in(a["name"]):
            c = creatives.get(key)
            if c is not None:
                db.add(AdCreativeAd(ad_id=a["ad_id"], creative_id=c.id, how="auto"))
                n += 1
                break
    if n:
        await db.flush()
    return n


async def running(db: AsyncSession, ids: list[int], on: date | None = None) -> set[int]:
    """Creatives whose ad spent money in the last 3 days: «Крутится»."""
    on = on or today()
    if not ids:
        return set()
    return set(await db.scalars(select(AdCreativeAd.creative_id).join(AdAdInsight, AdAdInsight.ad_id == AdCreativeAd.ad_id).where(
        AdCreativeAd.creative_id.in_(ids), AdAdInsight.spend > 0, AdAdInsight.day >= on - timedelta(days=IDLE_DAYS - 1)).distinct()))


async def frequency(db: AsyncSession, d1: date, d2: date) -> tuple[dict[int, float | None], dict[str, float | None]]:
    """Impressions / reach of each creative and each ad over the days (Meta's daily reach summed: close enough)."""
    links = dict((await db.execute(select(AdCreativeAd.ad_id, AdCreativeAd.creative_id))).all())
    imp_c: dict[int, list[int]] = {}
    per_ad: dict[str, list[int]] = {}
    for aid, imp, reach in (await db.execute(select(AdAdInsight.ad_id, func.sum(AdAdInsight.impressions), func.sum(AdAdInsight.reach))
                                             .where(AdAdInsight.day >= d1, AdAdInsight.day <= d2).group_by(AdAdInsight.ad_id))).all():
        per_ad[aid] = [int(imp or 0), int(reach or 0)]
        if aid in links:
            v = imp_c.setdefault(links[aid], [0, 0])
            v[0] += int(imp or 0)
            v[1] += int(reach or 0)

    def f(v):
        return round(v[0] / v[1], 2) if v[1] else None
    return {k: f(v) for k, v in imp_c.items()}, {k: f(v) for k, v in per_ad.items()}


async def results(db: AsyncSession, d1: date, d2: date, branches: set[int] | None) -> dict:
    """«Итоги по креативам»: the targetologist's report rows (same rules) by creative × branch, plus «Креатив не определён»
    (target leads without one), «Объявления без креатива» and the total."""
    from app.services import ad_report as rep

    data = await rep.build(db, d1, d2, branches, None, by_creative=True)
    by: dict[tuple[str, int | None], list[dict]] = {}
    for r in data["rows"]:
        by.setdefault((r["campaign_id"] or "", r["branch_id"]), []).append(r)
    return {"groups": by, "names": data["names"], "settings": data["settings"],
            "total": rep.total(data["rows"], branch_id=None, branch="Итого")}


def hint(row: dict, avg_cpl: float | None, school_cac: float | None, cfg: dict, freq: float | None) -> str | None:
    """«Мало данных» under the threshold of leads; «Отключить» when a lead costs 1.5× the week's average or the frequency
    is above 3; «Продлить» when it has payments and a student costs no more than the school's month average."""
    if row["leads"] < int(cfg.get("few") or 5):
        return "few"
    if (avg_cpl and row["cpl"] and row["cpl"] > float(cfg.get("cpl_k") or 1.5) * avg_cpl) or (freq and freq > float(cfg.get("freq_max") or 3)):
        return "off"
    if row["paid"] and row["cac"] is not None and (school_cac is None or row["cac"] <= school_cac):
        return "extend"
    return None


async def signals(db: AsyncSession, on: date | None = None) -> list[dict]:
    """The red marks of «Креативы» and «Итоги» (ТЗ, section 4). key: one task a day per key."""
    from app.services import ad_report as rep

    on = on or today()
    cfg = await rep.settings(db)
    out: list[dict] = []
    creatives = {c.id: c for c in await db.scalars(select(AdCreative).where(AdCreative.archived_at.is_(None)))}
    # 1. a lead of a creative costs 1.5× the average over the last 3 days (when it spent at least $5)
    d3 = on - timedelta(days=2)
    res = await results(db, d3, on, None)
    per: dict[str, dict] = {}
    for (key, _), rows in res["groups"].items():
        if key.isdigit():
            agg = per.setdefault(key, {"spend": 0.0, "spend_usd": 0.0, "leads": 0})
            for r in rows:
                agg["spend"] += r["spend"]
                agg["spend_usd"] += r["spend_usd"]
                agg["leads"] += r["leads"]
    tot_spend, tot_leads = sum(v["spend"] for v in per.values()), sum(v["leads"] for v in per.values())
    avg = tot_spend / tot_leads if tot_leads else None
    k = float(cfg.get("cpl_k") or 1.5)
    for key, v in per.items():
        c = creatives.get(int(key))
        if c is None or v["spend_usd"] < 5 or avg is None:
            continue
        cpl = v["spend"] / v["leads"] if v["leads"] else None
        if cpl is None or cpl > k * avg:
            out.append({"key": f"cpl:{c.id}", "kind": "cpl", "creative_id": c.id, "code": c.code,
                        "text": f"Креатив {c.code}: заявка за 3 дня дороже средней в {k:g} раза"})
    # 2. an ad's frequency above 3 in 7 days: «баннер надоел»
    _, per_ad = await frequency(db, on - timedelta(days=6), on)
    links = {x.ad_id: x.creative_id for x in await db.scalars(select(AdCreativeAd))}
    names = {a["ad_id"]: a for a in await ads(db, on)}
    fmax = float(cfg.get("freq_max") or 3)
    for aid, f in per_ad.items():
        if f and f > fmax:
            c = creatives.get(links.get(aid) or 0)
            label = c.code if c else (names.get(aid) or {}).get("name") or aid
            out.append({"key": f"freq:{aid}", "kind": "freq", "creative_id": c.id if c else None, "code": c.code if c else None,
                        "text": f"Объявление {label}: частота {f:g} за 7 дней, баннер надоел"})
    # 3. the month's spend share of an audience or a branch is more than 10 points off the plan
    m1 = on.replace(day=1)
    month = await results(db, m1, on, None)
    spend_aud: dict[str, float] = {}
    spend_br: dict[int, float] = {}
    total = 0.0
    for (key, br), rows in month["groups"].items():
        s = sum(r["spend"] for r in rows)
        if not s:
            continue
        total += s
        if br:
            spend_br[br] = spend_br.get(br, 0) + s
        c = creatives.get(int(key)) if key.isdigit() else None
        if c and c.audience:
            spend_aud[c.audience] = spend_aud.get(c.audience, 0) + s
    linked_total = sum(spend_aud.values())
    if linked_total and on.day >= 7:  # shares only once creatives carry spend, and not in the month's first days
        for aud, plan in (cfg.get("aud_shares") or {}).items():
            fact = 100 * spend_aud.get(aud, 0) / linked_total
            if abs(fact - float(plan)) > 10:
                out.append({"key": f"share:a:{aud}", "kind": "share", "text": f"Аудитория «{aud}»: {fact:.0f}% расхода месяца при плане {float(plan):g}%"})
    if total and on.day >= 7:
        for br, plan in (cfg.get("branch_shares") or {}).items():
            fact = 100 * spend_br.get(int(br), 0) / total
            if abs(fact - float(plan)) > 10:
                name = month["names"].get(int(br)) or br
                out.append({"key": f"share:b:{br}", "kind": "share", "text": f"Филиал {name}: {fact:.0f}% расхода месяца при плане {float(plan):g}%"})
    # 4. fewer than 8 creatives ready for the new week (from Friday for the next Monday; on Monday for this one)
    wk = monday(on) + timedelta(days=7) if on.weekday() >= 4 else monday(on) if on.weekday() == 0 else None
    if wk:
        ready = sum(1 for c in creatives.values() if c.week == wk and c.status in ("review", "approved"))
        need = int(cfg.get("per_week") or 8)
        if ready < need:
            out.append({"key": f"week:{wk}", "kind": "week", "text": f"На неделю {wk:%d.%m} готово {ready} креативов из {need}"})
    # 5. «На одобрении» longer than 2 days: a reminder to the director
    t = now()
    for c in creatives.values():
        if c.status == "review" and c.review_since and t - c.review_since > timedelta(days=2):
            out.append({"key": f"review:{c.id}", "kind": "review", "creative_id": c.id, "code": c.code, "director": True,
                        "text": f"Креатив {c.code} ждёт одобрения больше 2 дней"})
    # 6. approved and not tied to an ad for 3 days; an ad spending without a creative
    linked = set(links.values())
    for c in creatives.values():
        if c.status == "approved" and c.id not in linked and c.decided_at and t - c.decided_at > timedelta(days=3):
            out.append({"key": f"unlinked:{c.id}", "kind": "unlinked", "creative_id": c.id, "code": c.code,
                        "text": f"Креатив {c.code} одобрен, но не привязан к объявлению"})
    for a in names.values():
        if a["running"] and not a["creative_id"]:
            where = " / ".join(x for x in (a["campaign"], a["adset"]) if x)
            out.append({"key": f"noad:{a['ad_id']}", "kind": "noad", "ad_id": a["ad_id"],
                        "text": f"Объявление «{a['name'] or a['ad_id']}» ({where}, id {a['ad_id']}) тратит деньги без креатива"})
    return out


async def tick(db: AsyncSession, t: datetime | None = None) -> int:
    """Once a day from 10:00: ONE task «Сигналы рекламы» for the targetologists with every signal in its description, and one
    for the director when creatives wait for approval. A new day's task replaces yesterday's open one."""
    from app.models import Role, Setting, Task, TaskAssignee, User, UserRole
    from app.models.work import TaskStatus

    t = t or now()
    lt = local(t)
    if lt.time() < time(10, 0):
        return 0
    d = lt.date()
    row = await db.scalar(select(Setting).where(Setting.key == "ad_signals"))
    sent = dict(((row.value or {}).get("v") or {})) if row else {}
    if sent.get("day") == d.isoformat():
        return 0
    await autolink(db)
    sigs = await signals(db, d)
    staff = list(await db.execute(select(User.id, Role.code, Role.name).join(UserRole, UserRole.user_id == User.id)
                                  .join(Role, Role.id == UserRole.role_id).where(User.is_active.is_(True), User.archived_at.is_(None),
                                                                                 Role.archived_at.is_(None))))
    targets = sorted({u for u, code, name in staff if code in ("target", "targetologist") or "таргет" in (name or "").lower()})
    owners = sorted({u for u, code, _ in staff if code == "owner"})
    # yesterday's open signal tasks are replaced by today's
    for old in await db.scalars(select(Task).where(Task.auto_kind == "ad_signal", Task.status.in_((TaskStatus.NEW, TaskStatus.IN_PROGRESS)))):
        old.status = TaskStatus.CANCELLED
    n = 0
    for director, title in ((False, "Сигналы рекламы"), (True, "Креативы ждут одобрения")):
        part = [x for x in sigs if bool(x.get("director")) == director]
        who = owners if director else (targets or owners)
        if not part or not who:
            continue
        task = Task(title=f"{title} на {d:%d.%m}: {len(part)}", description="\n".join(f"• {x['text']}" for x in part),
                    creator_id=who[0], due_at=at_local(d, time(19, 0)), status=TaskStatus.NEW, auto_kind="ad_signal",
                    link_type="creative" if len(part) == 1 and part[0].get("creative_id") else None,
                    link_id=part[0].get("creative_id") if len(part) == 1 else None)
        db.add(task)
        await db.flush()
        for u in who:
            db.add(TaskAssignee(task_id=task.id, user_id=u))
        n += 1
    value = {"day": d.isoformat()}
    if row is None:
        db.add(Setting(key="ad_signals", value={"v": value}))
    else:
        row.value = {"v": value}
    await db.flush()
    return n
