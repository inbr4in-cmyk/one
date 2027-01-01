"""«Найм» (owner's ТЗ 23.12.2026): vacancies, the hiring funnel, candidates, interviews with score sheets, HR documents.

A funnel of its own: never mixed with the sales leads or their reports."""
from sqlalchemy import Boolean, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import ArchiveMixin, Base, IdMixin, TimestampMixin
from app.models._types import DT, DTN, DateN, Int, IntN, Json, StrN, TextN, fk


class HireStage(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "hire_stages"

    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    sort: Mapped[Int]
    hang_hours: Mapped[IntN]  # a card staying longer is «зависла»; None = no clock
    kind: Mapped[str] = mapped_column(String(12), default="work")  # work | won | lost | reserve
    teacher_only: Mapped[bool] = mapped_column(Boolean, default=False)  # «Пробный урок и тест»: only teacher vacancies


class Vacancy(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "hire_vacancies"

    title: Mapped[str] = mapped_column(String(255))
    role_id: Mapped[int | None] = fk("roles.id", nullable=True)
    branch_ids: Mapped[list] = mapped_column(JSONB, default=list)  # empty = both branches
    headcount: Mapped[int] = mapped_column(Integer, default=1)
    need_by: Mapped[DateN]
    employment: Mapped[StrN]  # полная, частичная…
    schedule: Mapped[StrN]
    pay_scheme: Mapped[str] = mapped_column(String(8), default="rates")
    salary: Mapped[Int]
    salary_text: Mapped[StrN]  # the range for the ad
    requirements: Mapped[TextN]
    duties: Mapped[TextN]
    conditions: Mapped[TextN]
    ad_ru: Mapped[TextN]
    ad_kk: Mapped[TextN]
    owner_id: Mapped[int | None] = fk("users.id", nullable=True)  # who runs the hiring
    interviewer_ids: Mapped[list] = mapped_column(JSONB, default=list)
    form_code: Mapped[StrN]
    course_ids: Mapped[list] = mapped_column(JSONB, default=list)
    mentor_id: Mapped[int | None] = fk("users.id", nullable=True)
    intern_days: Mapped[int] = mapped_column(Integer, default=5)
    hh_publish: Mapped[bool] = mapped_column(Boolean, default=False)
    hh_url: Mapped[StrN]
    hh_id: Mapped[str | None] = mapped_column(String(20), default=None)  # the vacancy on hh.kz whose responses come here
    status: Mapped[str] = mapped_column(String(12), default="draft")  # draft | open | paused | closed
    opened_at: Mapped[DTN]
    closed_at: Mapped[DTN]
    created_by: Mapped[IntN]


class Candidate(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "hire_candidates"

    full_name: Mapped[str] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(32), index=True, default=None)
    email: Mapped[StrN]
    birth_date: Mapped[DateN]
    district: Mapped[StrN]
    languages: Mapped[list] = mapped_column(JSONB, default=list)  # ["ru", "kk", "en"]
    english_claimed: Mapped[StrN]
    english_test: Mapped[StrN]
    education: Mapped[list] = mapped_column(JSONB, default=list)  # [{"place", "what", "years"}]
    experience: Mapped[list] = mapped_column(JSONB, default=list)  # [{"place", "role", "from", "to"}]
    certificates: Mapped[TextN]
    salary_expect: Mapped[StrN]  # seen only with hiring.pii
    schedule_pref: Mapped[StrN]
    ready_from: Mapped[DateN]
    consent_at: Mapped[DTN]
    consent_source: Mapped[StrN]
    vacancy_id: Mapped[int | None] = fk("hire_vacancies.id", nullable=True)
    branch_id: Mapped[int | None] = fk("branches.id", nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="self")
    hh_negotiation_id: Mapped[str | None] = mapped_column(String(40), unique=True, index=True, default=None)  # the response on hh.kz
    hh_resume_id: Mapped[str | None] = mapped_column(String(64), default=None)
    referrer_id: Mapped[int | None] = fk("users.id", nullable=True)
    owner_id: Mapped[int | None] = fk("users.id", nullable=True)
    stage_id: Mapped[int] = fk("hire_stages.id")
    stage_changed_at: Mapped[DT]
    hang_noted_at: Mapped[DTN]  # «зависла» was told for the current stage
    tags: Mapped[list] = mapped_column(JSONB, default=list)
    lost_reason: Mapped[StrN]
    lost_note: Mapped[TextN]
    reserve_role_id: Mapped[int | None] = fk("roles.id", nullable=True)
    offer: Mapped[dict | None] = mapped_column(JSONB, nullable=True, default=None)  # {..., "status": draft|asked|approved|sent}
    user_id: Mapped[int | None] = fk("users.id", nullable=True)  # the intern's / employee's account
    mentor_id: Mapped[int | None] = fk("users.id", nullable=True)
    intern_from: Mapped[DateN]
    intern_until: Mapped[DateN]
    intern_result: Mapped[TextN]
    hire_data: Mapped[Json]  # the fields asked at «Приём» (document, address…), sealed
    hired_at: Mapped[DTN]
    employment_status: Mapped[StrN]  # onboarding («Оформляется») | working («Работает»)
    score: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)


class CandidateEvent(IdMixin, Base):
    __tablename__ = "hire_events"

    candidate_id: Mapped[int] = fk("hire_candidates.id")
    at: Mapped[DT]
    kind: Mapped[str] = mapped_column(String(16))  # created | stage | comment | edit | vacancy | file | interview | score | offer | lost | intern | hired
    text: Mapped[TextN]
    actor_id: Mapped[IntN]
    meta: Mapped[Json]


class CandidateFile(IdMixin, TimestampMixin, Base):
    __tablename__ = "hire_files"

    candidate_id: Mapped[int] = fk("hire_candidates.id")
    file_key: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(16), default="resume")  # resume | certificate | video | other
    created_by: Mapped[IntN]


class Interview(IdMixin, TimestampMixin, Base):
    __tablename__ = "hire_interviews"

    candidate_id: Mapped[int] = fk("hire_candidates.id")
    kind: Mapped[str] = mapped_column(String(12), default="interview")  # interview | demo
    starts_at: Mapped[DT]
    minutes: Mapped[int] = mapped_column(Integer, default=45)
    branch_id: Mapped[int | None] = fk("branches.id", nullable=True)
    room_id: Mapped[int | None] = fk("rooms.id", nullable=True)
    online_url: Mapped[StrN]
    interviewer_ids: Mapped[list] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(String(12), default="planned")  # planned | done | cancelled
    reminded: Mapped[bool] = mapped_column(Boolean, default=False)
    asked_form: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[IntN]


class InterviewScore(IdMixin, TimestampMixin, Base):
    __tablename__ = "hire_scores"
    __table_args__ = (UniqueConstraint("interview_id", "user_id"),)

    interview_id: Mapped[int] = fk("hire_interviews.id")
    candidate_id: Mapped[int] = fk("hire_candidates.id")
    user_id: Mapped[int] = fk("users.id")
    form_code: Mapped[StrN]
    answers: Mapped[list] = mapped_column(JSONB, default=list)  # [{"name", "weight", "score", "comment"}]
    total: Mapped[float] = mapped_column(Float, default=0)
    verdict: Mapped[str] = mapped_column(String(8), default="maybe")  # yes | no | maybe
    comment: Mapped[TextN]


class HrDocument(IdMixin, TimestampMixin, Base):
    __tablename__ = "hr_documents"
    __table_args__ = (UniqueConstraint("kind", "number"),)

    kind: Mapped[str] = mapped_column(String(16))  # hire_order | labour_contract (more kinds later)
    number: Mapped[str] = mapped_column(String(32))
    seq: Mapped[Int]
    year: Mapped[Int]
    doc_date: Mapped[DateN]
    user_id: Mapped[int | None] = fk("users.id", nullable=True)
    candidate_id: Mapped[int | None] = fk("hire_candidates.id", nullable=True)
    branch_id: Mapped[int | None] = fk("branches.id", nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="waiting")  # waiting | ready | signed | void
    data: Mapped[Json]  # frozen values at signing
    template: Mapped[str | None] = mapped_column(String(40), default=None)  # the contract blank (position) it is made from
    scan_path: Mapped[StrN]
    scan_name: Mapped[StrN]
    void_reason: Mapped[str | None] = mapped_column(Text, default=None)
    signed_at: Mapped[DTN]
    created_by: Mapped[IntN]
