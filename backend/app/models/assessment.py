"""Placement test (QR), final level tests (150 points) and staff training tests."""

from sqlalchemy import Boolean, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import ArchiveMixin, Base, IdMixin, TimestampMixin
from app.models._types import DT, DTN, D, Int, IntN, Json, StrN, TextN, fk


class Test(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "tests"
    __test__ = False  # not a pytest class

    kind: Mapped[str] = mapped_column(String(16))  # placement | progress | final | training
    title: Mapped[str] = mapped_column(String(255))
    level_id: Mapped[int | None] = fk("levels.id", nullable=True)
    max_score: Mapped[int] = mapped_column(default=150)
    pass_score: Mapped[IntN]
    time_limit_min: Mapped[IntN]
    # placement: [{"min": 0, "level_id": 1}, {"min": 20, "level_id": 2}, ...]
    scale: Mapped[Json]
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
    # A test made of timed stages (owner, 25.11.2026): [{"id", "section", "title", "hint", "minutes", "text", "audio",
    # "words", "seconds"}]. Every stage is one page with its own time; no way back to a finished stage.
    parts: Mapped[list | None] = mapped_column(JSONB, nullable=True, default=None)


class Question(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "questions"

    test_id: Mapped[int] = fk("tests.id")
    order: Mapped[Int]
    # single | multi | input (a typed answer checked against `accept`) | text (manual) | video (speaking, manual)
    kind: Mapped[str] = mapped_column(String(16), default="single")
    part: Mapped[str | None] = mapped_column(String(16), nullable=True, default=None)  # the stage of Test.parts it belongs to
    accept: Mapped[list | None] = mapped_column(JSONB, nullable=True, default=None)  # input: the answers counted as right
    text: Mapped[str] = mapped_column(String(2000))
    options: Mapped[Json]  # ["a", "b", ...]
    correct: Mapped[Json]  # [index, ...]; never sent to test takers
    points: Mapped[int] = mapped_column(default=1)


class Attempt(IdMixin, TimestampMixin, Base):
    __tablename__ = "attempts"

    test_id: Mapped[int] = fk("tests.id")
    student_id: Mapped[int | None] = fk("students.id", nullable=True)
    lead_id: Mapped[int | None] = fk("leads.id", nullable=True)
    user_id: Mapped[int | None] = fk("users.id", nullable=True)
    branch_id: Mapped[int | None] = fk("branches.id", nullable=True)
    taker_name: Mapped[StrN]
    taker_phone: Mapped[StrN]
    answers: Mapped[Json]
    auto_score: Mapped[Int]
    manual_score: Mapped[IntN]
    score: Mapped[Int]
    # in_progress | needs_review | done
    status: Mapped[str] = mapped_column(String(16), default="in_progress")
    recommended_level_id: Mapped[int | None] = fk("levels.id", nullable=True)
    started_at: Mapped[DT]
    finished_at: Mapped[DTN]
    reviewed_by: Mapped[IntN]
    # a group test taken online: the student's own order of questions, where he is, how long it took
    session_id: Mapped[int | None] = fk("test_sessions.id", nullable=True)
    q_order: Mapped[list | None] = mapped_column(JSONB, nullable=True, default=None)
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    duration_sec: Mapped[IntN]
    # an open test by link (owner, 03.12.2026): sha256 of the key the pupil's browser holds; cleared by «Восстановить»
    access_key: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    voided_at: Mapped[DTN]  # left the test page: annulled until the teacher restores it
    restores: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    session_ids: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True, default=None)  # every day it was taken in (owner, 18.12.2026)
    parts_done: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True, default=None)  # stages closed on an earlier day
    left_at: Mapped[DTN]  # left the page; back within LEAVE_GRACE the test goes on (owner, 18.12.2026: «вылетает»)
    leaves: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    part_started_at: Mapped[DTN]  # a staged test: when the current stage began for this person
    marks: Mapped[dict | None] = mapped_column(JSONB, nullable=True, default=None)  # manual points: {question id: points}
    trial: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # staff trying the test themselves


class OldTestScore(IdMixin, TimestampMixin, ArchiveMixin, Base):
    """A score a student got before the tests moved to the site, typed in by hand (owner, 05.12.2026):
    «Elementary · Progress Test 1 · 75»."""
    __tablename__ = "old_test_scores"

    student_id: Mapped[int] = fk("students.id")
    level_id: Mapped[int] = fk("levels.id", index=False)
    kind: Mapped[str] = mapped_column(String(16))  # progress | final
    number: Mapped[int] = mapped_column(Integer, default=1)  # Progress Test 1, 2, …
    score: Mapped[int] = mapped_column(Integer)
    max_score: Mapped[int] = mapped_column(Integer, default=100)
    taken_on: Mapped[D]
    added_by: Mapped[int | None] = fk("users.id", nullable=True, index=False)

    @property
    def title(self) -> str:
        return "Final Test" if self.kind == "final" else f"Progress Test {self.number}"


class TestSession(IdMixin, TimestampMixin, Base):
    """A test of the bank planned for a group's lesson. planned → running (the teacher starts it, timer) → finished."""
    __tablename__ = "test_sessions"
    __test__ = False

    test_id: Mapped[int] = fk("tests.id")
    group_id: Mapped[int] = fk("groups.id")
    lesson_id: Mapped[int | None] = fk("lessons.id", nullable=True)
    branch_id: Mapped[int] = fk("branches.id")
    time_limit_min: Mapped[int] = mapped_column(Integer, default=60, server_default="60")
    status: Mapped[str] = mapped_column(String(16), default="planned", server_default="planned")
    started_at: Mapped[DTN]
    ends_at: Mapped[DTN]
    finished_at: Mapped[DTN]
    created_by: Mapped[IntN]
    summary_at: Mapped[DTN]  # the summary of the results went to the methodist
    # the open link /test/{token}: no account, the pupil picks his name from the group's list
    token: Mapped[str | None] = mapped_column(String(40), unique=True, nullable=True, default=None)
    # owner 18.12.2026: a test in two days (the stages of this day) and a make-up for chosen students
    part_ids: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True, default=None)
    student_ids: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True, default=None)
    archived_at: Mapped[DTN]  # «Удалить» after it was held: hidden from the lists, the results stay (owner, 22.12.2026)


class Course(IdMixin, TimestampMixin, ArchiveMixin, Base):
    """Staff training base (ТЗ 15)."""

    __tablename__ = "training_courses"

    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[TextN]
    role_codes: Mapped[Json]  # ["teacher", "office_manager"]


class Material(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "training_materials"

    course_id: Mapped[int] = fk("training_courses.id")
    order: Mapped[Int]
    kind: Mapped[str] = mapped_column(String(16))  # video | document | test
    title: Mapped[str] = mapped_column(String(255))
    url: Mapped[StrN]
    body: Mapped[TextN]
    test_id: Mapped[int | None] = fk("tests.id", nullable=True)


class MaterialProgress(IdMixin, Base):
    __tablename__ = "training_progress"

    user_id: Mapped[int] = fk("users.id")
    material_id: Mapped[int] = fk("training_materials.id")
    done_at: Mapped[DT]
    score: Mapped[IntN]


class StaffTest(IdMixin, TimestampMixin, ArchiveMixin, Base):
    """A test for the staff in «Обучение» (owner, 10.12.2026): the admin picks the roles that see and take it. It may
    have several variants (А, В, С): a person gets one of them."""
    __tablename__ = "staff_tests"

    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[TextN]  # shown before the start
    scale: Mapped[TextN]  # how the points are read: «45–50 — отлично; …», shown with the result
    role_codes: Mapped[Json]  # ["sales", "office_manager"]; empty = every staff member
    minutes: Mapped[IntN]
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # [{"name": "А", "questions": [{"id", "kind": single|text, "text", "options": [..], "correct": index, "points",
    #   "rubric": text for the checker}]}]; `correct` and `rubric` never go to the one who takes the test
    variants: Mapped[list] = mapped_column(JSONB, default=list)
    created_by: Mapped[int | None] = fk("users.id", nullable=True, index=False)


class StaffTestAttempt(IdMixin, TimestampMixin, Base):
    __tablename__ = "staff_test_attempts"

    test_id: Mapped[int] = fk("staff_tests.id")
    user_id: Mapped[int] = fk("users.id")
    variant: Mapped[int] = mapped_column(Integer, default=0)
    answers: Mapped[dict] = mapped_column(JSONB, default=dict)  # {question id: option index | text}
    marks: Mapped[dict] = mapped_column(JSONB, default=dict)  # hand points of the written tasks: {question id: points}
    auto_score: Mapped[Int]
    score: Mapped[IntN]  # the total; empty until the written tasks are checked
    max_score: Mapped[Int]
    status: Mapped[str] = mapped_column(String(16), default="in_progress")  # in_progress | needs_review | done
    started_at: Mapped[DT]
    deadline: Mapped[DTN]
    finished_at: Mapped[DTN]
    reviewed_by: Mapped[int | None] = fk("users.id", nullable=True, index=False)
    comment: Mapped[TextN]
    retake: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # the admin allowed one more try


class Form(IdMixin, TimestampMixin, ArchiveMixin, Base):
    """An «анкета» (owner, 25.11.2026): sections of questions with branching, filled by a link. Open: anyone with the
    link, no account. Closed: signed-in users only. The answers are kept like applications and seen by admins only."""

    __tablename__ = "forms"

    code: Mapped[str] = mapped_column(String(40), unique=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[TextN]
    thanks: Mapped[TextN]
    token: Mapped[str] = mapped_column(String(40), unique=True)
    is_open: Mapped[bool] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # [{"id", "title", "text", "next", "questions": [{"id", "text", "kind", "required", "options": [{"text", "goto", "alert"}], ...}]}]
    sections: Mapped[list] = mapped_column(JSONB, default=list)


class FormResponse(IdMixin, Base):
    __tablename__ = "form_responses"

    form_id: Mapped[int] = fk("forms.id")
    at: Mapped[DT]
    branch_id: Mapped[int | None] = fk("branches.id", nullable=True)
    teacher_id: Mapped[int | None] = fk("users.id", nullable=True, index=False)
    user_id: Mapped[int | None] = fk("users.id", nullable=True, index=False)  # who filled it, when signed in
    name: Mapped[StrN]
    phone: Mapped[StrN]
    answers: Mapped[dict] = mapped_column(JSONB, default=dict)  # {question id: value}
    flags: Mapped[list] = mapped_column(JSONB, default=list)  # why the admin should call today
    status: Mapped[str] = mapped_column(String(16), default="new")  # new | done
    done_by: Mapped[int | None] = fk("users.id", nullable=True, index=False)
    done_at: Mapped[DTN]
    note: Mapped[TextN]


class Diagnostic(IdMixin, TimestampMixin, Base):
    """«Диагностика» (owner 18.12.2026): the placement test for a new client (a lead) or a student again after a level.
    The test is the school's own page (kids or adults), kept in storage, opened by a one-time link."""
    __tablename__ = "diagnostics"

    kind: Mapped[str] = mapped_column(String(16))  # kids | adults
    token: Mapped[str] = mapped_column(String(40), unique=True)
    lead_id: Mapped[int | None] = fk("leads.id", nullable=True)
    student_id: Mapped[int | None] = fk("students.id", nullable=True)
    branch_id: Mapped[int | None] = fk("branches.id", nullable=True)
    name: Mapped[StrN]
    phone: Mapped[StrN]
    created_by: Mapped[IntN]
    status: Mapped[str] = mapped_column(String(16), default="sent", server_default="sent")  # sent | done | cancelled
    done_at: Mapped[DTN]
    score: Mapped[IntN]  # the overall percent the page gives
    level_idx: Mapped[IntN]
    level_name: Mapped[StrN]
    level_code: Mapped[StrN]
    parts: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True, default=None)  # section → percent
    topics: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True, default=None)
    record: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True, default=None)  # the page's own record
