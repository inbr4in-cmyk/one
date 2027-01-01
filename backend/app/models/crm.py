from decimal import Decimal

from sqlalchemy import Boolean, Index, Integer, Numeric, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import ArchiveMixin, Base, IdMixin, TimestampMixin
from app.models._types import DT, DTN, D, DateN, Int, IntN, Json, StrN, TextN, fk


class LeadSource:
    SALES = "sales"  # cold calls, invitations
    QR = "qr"  # placement test via QR
    SITE = "site"
    INSTAGRAM = "instagram"
    WHATSAPP = "whatsapp"
    REFERRAL = "referral"
    RETURN = "return"  # former student back in the «Возврат» funnel
    WALK_IN = "walk_in"  # came to the reception
    CALL = "call"  # an incoming phone call (Binotel)
    IMPORT = "import"
    ALL = (SALES, QR, SITE, INSTAGRAM, WHATSAPP, REFERRAL, RETURN, WALK_IN, IMPORT)


class Pipeline(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "pipelines"

    name: Mapped[str] = mapped_column(String(120))
    code: Mapped[str] = mapped_column(String(32), unique=True)  # main | return


class LeadStage(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "lead_stages"

    pipeline_id: Mapped[int] = fk("pipelines.id")
    name: Mapped[str] = mapped_column(String(120))
    # new | contacted | trial_booked | trial_done | paid | lost (custom stages have custom codes)
    code: Mapped[str] = mapped_column(String(32))
    order: Mapped[Int]
    color: Mapped[str] = mapped_column(String(16), default="#5B6782")
    is_won: Mapped[bool] = mapped_column(Boolean, default=False)
    is_lost: Mapped[bool] = mapped_column(Boolean, default=False)
    # A lead sitting longer than this is «зависший» (ТЗ 9.2).
    stale_after_hours: Mapped[IntN]
    # Owner's rule 21.11.2026: hours the responsible manager has to work a lead on this stage (a note, a call, a
    # trial booking, a reply). After that the lead is «свободный»: everyone sees it, who works it first takes it.
    # On «Записан на пробный» the clock starts when the client did not come to the trial. Empty = no control.
    work_hours: Mapped[IntN]
    # What the manager does on this stage: shown under the column's name on the board (owner, 11.12.2026).
    hint: Mapped[str | None] = mapped_column(String(500), nullable=True, default=None)


class LeadStageAccess(IdMixin, Base):
    """The admin's table «сотрудник × этап воронки»: a row narrows what the person's role gives on that stage.
    No row = as the role says. level: none (the stage and its leads are hidden) | view (read only) |
    own (only the leads the person owns or is responsible for)."""

    __tablename__ = "lead_stage_access"
    __table_args__ = (UniqueConstraint("user_id", "stage_id"),)

    user_id: Mapped[int] = fk("users.id")
    stage_id: Mapped[int] = fk("lead_stages.id")
    level: Mapped[str] = mapped_column(String(8))


class Lead(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "leads"
    # QA H-15: one open lead per phone in a branch, even under parallel requests. A lead stops counting once it is
    # archived or became a student (the «Возврат» funnel then opens a new card for the same phone).
    __table_args__ = (
        Index("leads_open_phone_uq", "branch_id", "phone", unique=True,
              postgresql_where=text("archived_at IS NULL AND student_id IS NULL AND phone IS NOT NULL")),
    )

    full_name: Mapped[str] = mapped_column(String(255))
    phone: Mapped[StrN] = mapped_column(String(32), index=True, default=None)
    age: Mapped[IntN]
    parent_name: Mapped[StrN]
    parent_phone: Mapped[StrN]
    # Empty for a lead that wrote to Instagram/WhatsApp until staff pick the branch (on contact or trial booking).
    branch_id: Mapped[int | None] = fk("branches.id", nullable=True)
    pipeline_id: Mapped[int] = fk("pipelines.id")
    stage_id: Mapped[int] = fk("lead_stages.id")
    stage_changed_at: Mapped[DT]
    source: Mapped[str] = mapped_column(String(16))
    # Who attracted the lead: basis for sales KPI (ТЗ 9.1).
    owner_id: Mapped[int | None] = fk("users.id", nullable=True)
    assignee_id: Mapped[int | None] = fk("users.id", nullable=True)
    student_id: Mapped[int | None] = fk("students.id", nullable=True)
    level_id: Mapped[int | None] = fk("levels.id", nullable=True)
    placement_score: Mapped[IntN]
    trial_lesson_id: Mapped[int | None] = fk("lessons.id", nullable=True)
    lost_reason: Mapped[StrN]  # the manager's own words about the refusal
    # Why the lead refused (owner, 28.11.2026): one of services.crm.LOST_KINDS. Needed for the conversion numbers.
    lost_kind: Mapped[str | None] = mapped_column(String(16), default=None)
    next_action_at: Mapped[DTN]
    last_activity_at: Mapped[DTN]
    notes: Mapped[TextN]
    is_hot: Mapped[bool] = mapped_column(Boolean, default=False)
    work_due_at: Mapped[DTN]  # the responsible manager must work the lead before this moment
    free_since: Mapped[DTN]  # he did not: the lead is open to every manager until somebody works it
    # the day the client promised to pay after the trial (branch admin's dashboard «Должны купить сегодня», 17.12.2026)
    buy_on: Mapped[DateN]
    # The ad campaign the lead came from (owner's ТЗ 20.12.2026): Meta's campaign id, and how it was set:
    # code (the campaign's code in the first message) | auto (the only campaign running) | manual (the manager picked it)
    ad_campaign_id: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    ad_campaign_how: Mapped[str | None] = mapped_column(String(8), nullable=True, default=None)
    # the creative of the ad (owner's ТЗ «креативы», 26.12.2026): by its code in the first message, or set by hand
    ad_creative_id: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None, index=True)
    ad_creative_how: Mapped[str | None] = mapped_column(String(8), nullable=True, default=None)
    # «Не писать» (owner's ТЗ 26.12.2026): no touches, greetings or robot messages; answers and the trial reminder stay
    no_write: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    birth_date: Mapped[DateN]  # birthday greetings (owner's ТЗ 26.12.2026): of the child when child_name is set
    child_name: Mapped[str | None] = mapped_column(String(120), default=None)
    no_greet: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))  # «Не поздравлять»
    # repeated touches: {"n": sent touches, "at": when the last was sent, "task_id": the open touch task, "decide": task id}
    touch: Mapped[dict | None] = mapped_column(JSONB, nullable=True, default=None)


class LeadEvent(IdMixin, Base):
    __tablename__ = "lead_events"

    lead_id: Mapped[int] = fk("leads.id")
    at: Mapped[DT]
    # created | stage | call | note | message | test | trial | sale | lost | merge
    kind: Mapped[str] = mapped_column(String(24))
    text: Mapped[TextN]
    actor_id: Mapped[IntN]
    meta: Mapped[Json]


class ExternalContact(IdMixin, TimestampMixin, Base):
    """A person writing to us from Instagram Direct or WhatsApp."""

    __tablename__ = "external_contacts"
    __table_args__ = (UniqueConstraint("channel", "external_id"),)

    channel: Mapped[str] = mapped_column(String(16))  # instagram | whatsapp
    external_id: Mapped[str] = mapped_column(String(255))  # IG-scoped id or wa_id
    display_name: Mapped[StrN]
    username: Mapped[StrN]
    phone: Mapped[StrN]
    lead_id: Mapped[int | None] = fk("leads.id", nullable=True)
    student_id: Mapped[int | None] = fk("students.id", nullable=True)


class NotLead(IdMixin, TimestampMixin, Base):
    """«Это сотрудник» (owner, 15.12.2026): a phone or a chat that never makes a lead again. Numbers of working staff are
    skipped without a row here."""

    __tablename__ = "crm_not_leads"

    phone: Mapped[StrN]
    contact_id: Mapped[int | None] = fk("external_contacts.id", nullable=True)
    user_id: Mapped[int | None] = fk("users.id", nullable=True)  # the employee it is, when picked
    name: Mapped[StrN]
    created_by: Mapped[int | None] = fk("users.id", nullable=True)


class Conversation(IdMixin, TimestampMixin, Base):
    __tablename__ = "conversations"

    contact_id: Mapped[int] = fk("external_contacts.id")
    channel: Mapped[str] = mapped_column(String(16))
    branch_id: Mapped[int | None] = fk("branches.id", nullable=True)
    assignee_id: Mapped[int | None] = fk("users.id", nullable=True)
    unread: Mapped[Int]
    last_message_at: Mapped[DTN]
    last_inbound_at: Mapped[DTN]  # 24h customer-care window for free-form replies
    last_preview: Mapped[StrN]
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | closed
    # WhatsApp: which of the school's numbers the client wrote to — the branch id of that number; empty = the first
    # (main) number. The answer leaves from the same number.
    wa_line: Mapped[int | None] = mapped_column(Integer, nullable=True)


class ExternalMessage(IdMixin, Base):
    __tablename__ = "external_messages"

    conversation_id: Mapped[int] = fk("conversations.id")
    at: Mapped[DT]
    direction: Mapped[str] = mapped_column(String(4))  # in | out
    external_message_id: Mapped[StrN] = mapped_column(String(512), unique=True, default=None)
    kind: Mapped[str] = mapped_column(String(16), default="text")  # text | image | audio | file | story_reply | template
    text: Mapped[TextN]
    media_url: Mapped[TextN]  # Meta's signed links are longer than 255 characters
    # queued | sent | delivered | read | failed | received
    status: Mapped[str] = mapped_column(String(16), default="received")
    error: Mapped[TextN]
    sender_id: Mapped[IntN]
    bot: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))  # written by the night bot


class BotSession(IdMixin, TimestampMixin, Base):
    """One night of the bot in one chat (owner, 18.12.2026): what it learned about the client and the summary that the
    manager gets as a task at the start of the working day."""

    __tablename__ = "bot_sessions"

    conversation_id: Mapped[int] = fk("conversations.id")
    lead_id: Mapped[int | None] = fk("leads.id", nullable=True)
    started_at: Mapped[DT]
    last_at: Mapped[DTN]
    replies: Mapped[Int]
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | done | stopped
    data: Mapped[Json]
    summary: Mapped[TextN]
    error: Mapped[TextN]
    task_id: Mapped[IntN]
    last_in_id: Mapped[IntN]  # the client's message the bot looked at last


class FxRate(IdMixin, Base):
    """The National Bank of Kazakhstan's official tenge rate of one day (owner, 12.12.2026: «доллар курс делай онлайн»)."""

    __tablename__ = "fx_rates"
    __table_args__ = (UniqueConstraint("day", "code"),)

    day: Mapped[D]
    code: Mapped[str] = mapped_column(String(8))
    kzt: Mapped[Decimal] = mapped_column(Numeric(12, 4))
    synced_at: Mapped[DT]


class AdInsight(IdMixin, Base):
    """Facebook / Instagram ads statistics of one campaign for one day, read from Meta (owner, 28.11.2026).
    Money is in the ad account's currency, with cents: it is Meta's number, not our tenge ledger."""

    __tablename__ = "ad_insights"
    __table_args__ = (UniqueConstraint("day", "campaign_id"),)

    day: Mapped[D]
    campaign_id: Mapped[str] = mapped_column(String(64))
    campaign_name: Mapped[str] = mapped_column(String(255), default="")
    currency: Mapped[str] = mapped_column(String(8), default="")
    spend: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    impressions: Mapped[Int]
    reach: Mapped[Int]
    clicks: Mapped[Int]
    link_clicks: Mapped[Int]
    results: Mapped[Int]  # leads and conversations started, as Meta counts them
    synced_at: Mapped[DT]


class AdCampaign(IdMixin, TimestampMixin, Base):
    """What the school adds to a Meta campaign for the targetologist's report (ТЗ 20.12.2026): its branch, the code in
    the ad's ready greeting, and the targetologist's own notes. The campaign's numbers stay in ad_insights."""

    __tablename__ = "ad_campaigns"

    campaign_id: Mapped[str] = mapped_column(String(64), unique=True)
    branch_id: Mapped[int | None] = fk("branches.id", nullable=True)
    code: Mapped[str | None] = mapped_column(String(32), unique=True, nullable=True, default=None)
    goal: Mapped[TextN]
    creative: Mapped[TextN]
    budget: Mapped[IntN]
    decision: Mapped[TextN]
    updated_by: Mapped[IntN]


class AdDayNote(IdMixin, TimestampMixin, Base):
    """The targetologist's comment to one row of «По дням»: day × branch (0 = none) × campaign ('' = without one)."""

    __tablename__ = "ad_day_notes"
    __table_args__ = (UniqueConstraint("day", "branch_id", "campaign_id"),)

    day: Mapped[D]
    branch_id: Mapped[int] = mapped_column(Integer, default=0)
    campaign_id: Mapped[str] = mapped_column(String(64), default="")
    text: Mapped[str] = mapped_column(String(2000))
    updated_by: Mapped[IntN]


class AdAdInsight(IdMixin, Base):
    """One ad (a video or a picture) of a campaign for one day (owner, 14.12.2026: «какое видео сколько клик»)."""

    __tablename__ = "ad_ad_insights"
    __table_args__ = (UniqueConstraint("day", "ad_id"),)

    day: Mapped[D]
    ad_id: Mapped[str] = mapped_column(String(64))
    ad_name: Mapped[str] = mapped_column(String(255), default="")
    adset_name: Mapped[str] = mapped_column(String(255), default="")
    campaign_id: Mapped[str] = mapped_column(String(64), index=True)
    spend: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    impressions: Mapped[Int]
    clicks: Mapped[Int]
    link_clicks: Mapped[Int]
    results: Mapped[Int]
    reach: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # for the frequency (ТЗ креативов)
    synced_at: Mapped[DT]


class AdCreative(IdMixin, TimestampMixin, ArchiveMixin, Base):
    """One creative of the targetologist's library (owner's ТЗ 26.12.2026): the week's number К1–К8, its short code
    «К3-2812» (written in the ad's greeting after the campaign's code), texts, banner, director's approval."""

    __tablename__ = "ad_creatives"

    week: Mapped[D]  # the Monday
    num: Mapped[int] = mapped_column(Integer)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    old_code: Mapped[StrN]
    branch_id: Mapped[int | None] = fk("branches.id", nullable=True)  # None: both branches
    audience: Mapped[str] = mapped_column(String(64), default="")
    hook: Mapped[TextN]
    text_ru: Mapped[TextN]
    text_kk: Mapped[TextN]
    banner_url: Mapped[StrN]
    banner_key: Mapped[StrN]
    story_url: Mapped[StrN]
    story_key: Mapped[StrN]
    status: Mapped[str] = mapped_column(String(12), default="draft")  # draft | review | approved | rejected
    comment: Mapped[TextN]  # the director's
    created_by: Mapped[IntN]
    via_ai: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    decided_by: Mapped[IntN]
    decided_at: Mapped[DTN]
    review_since: Mapped[DTN]


class AdCreativeAd(IdMixin, TimestampMixin, Base):
    """A Meta ad shows one creative; a creative may run in many ads (groups, both campaigns)."""

    __tablename__ = "ad_creative_ads"

    ad_id: Mapped[str] = mapped_column(String(64), unique=True)
    creative_id: Mapped[int] = fk("ad_creatives.id")
    how: Mapped[str] = mapped_column(String(8), default="manual")  # manual | auto (the ad's name holds the code)
    by: Mapped[IntN]


class AdCreativeDecision(IdMixin, TimestampMixin, Base):
    """The targetologist's decision on a creative for one week of «Итоги по креативам»."""

    __tablename__ = "ad_creative_decisions"
    __table_args__ = (UniqueConstraint("creative_id", "week"),)

    creative_id: Mapped[int] = fk("ad_creatives.id")
    week: Mapped[D]
    decision: Mapped[str] = mapped_column(String(16))  # extend | off | banner | few
    note: Mapped[TextN]
    by: Mapped[IntN]


class AdAgeInsight(IdMixin, Base):
    """The whole ad account by day and age group (owner, 12.12.2026: «Аудитория по возрасту» on the dashboard)."""

    __tablename__ = "ad_age_insights"
    __table_args__ = (UniqueConstraint("day", "age"),)

    day: Mapped[D]
    age: Mapped[str] = mapped_column(String(16))
    spend: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    impressions: Mapped[Int]
    clicks: Mapped[Int]
    results: Mapped[Int]
    synced_at: Mapped[DT]


class PhoneCall(IdMixin, Base):
    """A call read from the Binotel telephony (owner, 28.11.2026). One row per call, so a call is never taken twice."""

    __tablename__ = "phone_calls"

    external_id: Mapped[str] = mapped_column(String(64), unique=True)  # Binotel generalCallID
    started_at: Mapped[DT]
    incoming: Mapped[bool] = mapped_column(Boolean, default=True)
    phone: Mapped[str] = mapped_column(String(32), default="")  # the client's number, +7…
    line: Mapped[StrN]  # the school's number that was called
    internal: Mapped[StrN]  # the employee's internal number
    employee: Mapped[StrN]
    disposition: Mapped[str] = mapped_column(String(32), default="")
    answered: Mapped[bool] = mapped_column(Boolean, default=False)
    waitsec: Mapped[Int]
    billsec: Mapped[Int]
    lead_id: Mapped[int | None] = fk("leads.id", nullable=True)
    student_id: Mapped[int | None] = fk("students.id", nullable=True)


class CapiEvent(IdMixin, TimestampMixin, Base):
    """Meta Conversions API (owner, 24.12.2026): one row per event the programme tells Meta about, sent once.

    kind: lead | trial_booked | trial_done | purchase; ref_id: the lead (lead, trials) or the first payment (purchase)."""

    __tablename__ = "capi_events"
    __table_args__ = (UniqueConstraint("kind", "ref_id"),)

    kind: Mapped[str] = mapped_column(String(16))
    ref_id: Mapped[int] = mapped_column(Integer)
    lead_id: Mapped[int | None] = fk("leads.id", nullable=True)
    event_time: Mapped[DT]
    value: Mapped[Int]
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | sent | error
    tries: Mapped[Int]
    error: Mapped[TextN]
    sent_at: Mapped[DTN]
