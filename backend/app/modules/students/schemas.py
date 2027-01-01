from datetime import date, datetime

from pydantic import BaseModel, Field

from app.core.schemas import In, ORM


class GuardianIn(In):
    full_name: str = Field(min_length=2, max_length=255)
    phone: str = Field(max_length=32)
    relation: str | None = Field(default=None, max_length=255)
    whatsapp: str | None = Field(default=None, max_length=32)
    notify: bool = True
    locale: str = Field(default="ru", pattern="^(ru|kk)$")


class StudentIn(In):
    full_name: str = Field(min_length=2, max_length=255)
    birth_date: date | None = None
    phone: str | None = Field(default=None, max_length=32)
    branch_id: int
    level_id: int | None = None
    source: str | None = Field(default=None, max_length=255)
    status: str = "active"
    notes: str | None = Field(default=None, max_length=4000)
    guardians: list[GuardianIn] = []
    create_account: bool = True
    contract_no: str | None = Field(default=None, max_length=64)
    contract_date: date | None = None


class StudentPatch(In):
    full_name: str | None = Field(default=None, max_length=255)
    birth_date: date | None = None
    phone: str | None = Field(default=None, max_length=32)
    level_id: int | None = None
    source: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=4000)
    photo_url: str | None = Field(default=None, max_length=255)
    contract_no: str | None = Field(default=None, max_length=64)
    contract_date: date | None = None
    name_en: str | None = Field(default=None, max_length=255)  # Latin name for certificates
    gender: str | None = Field(default=None, pattern="^(m|f)$")
    study_start: date | None = None  # «Дата начала обучения в школе» (справка)
    no_greet: bool | None = None  # «Не поздравлять» (ТЗ 26.12.2026)
    # manual status: studying / finished the course / left (freezes have their own flow)
    status: str | None = Field(default=None, pattern="^(active|finished|left|waiting)$")
    # With status «left»: why (the methodist's decision needs it; other staff may add what they know).
    leave_reason: str | None = Field(default=None, max_length=500)
    return_note: str | None = Field(default=None, max_length=500)
    # The day the student actually stopped coming (may be in the past) and when they plan to come back.
    left_on: date | None = None
    return_on: date | None = None


class LeaveDecisionIn(In):
    # True = the student really leaves; False = stays and keeps studying.
    left: bool
    reason: str = Field(min_length=3, max_length=500)
    return_note: str | None = Field(default=None, max_length=500)
    left_on: date | None = None
    return_on: date | None = None


class GuardianPatch(In):
    full_name: str | None = Field(default=None, min_length=2, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    relation: str | None = Field(default=None, max_length=255)
    notify: bool | None = None


class GuardianOut(BaseModel):
    id: int
    user_id: int
    full_name: str
    phone: str | None
    relation: str | None
    notify: bool


class StudentListOut(BaseModel):
    id: int
    full_name: str
    phone: str | None
    branch_id: int
    level_id: int | None
    status: str
    group_names: list[str] = []
    lessons_left: int
    money_balance: int
    last_payment_at: datetime | None
    last_visit_at: datetime | None
    age: int | None = None
    birth_date: date | None = None  # the «День рождения» column (owner, 15.12.2026)
    months: int | None = None  # how long the student has been with the school
    # the teacher's view: only who the student is and how to reach the parents; money and the rest are closed
    limited: bool = False


class BalanceOut(BaseModel):
    lessons_paid: int
    lessons_done: int
    lessons_left: int
    money_balance: int
    lesson_price: int


class StudentOut(StudentListOut):
    birth_date: date | None
    no_greet: bool = False
    gift_until: date | None = None  # birthday gift of a former student
    portal_login: str | None = None  # the login of a student without his own phone
    photo_url: str | None
    source: str | None
    notes: str | None
    contract_no: str | None = None
    contract_date: date | None = None
    name_en: str | None = None
    gender: str | None = None
    study_start: date | None = None
    sales_user_id: int | None
    office_user_id: int | None
    user_id: int | None
    stars: int
    coins: int = 0
    balance: BalanceOut
    guardians: list[GuardianOut] = []
    groups: list[dict] = []
    created_at: datetime
    archived_at: datetime | None
    # Current subscription (абонемент): {name, valid_to} or None
    subscription: dict | None = None
    # «Ушёл» waits for the methodist: {at, by} or None; who may decide; the saved reason and return note.
    leave_request: dict | None = None
    can_decide_leave: bool = False
    leave_reason: str | None = None
    return_note: str | None = None
    # Money of the latest course payment that can still be turned into a book payment
    book_from_payment: int = 0


class LedgerOut(ORM):
    id: int
    at: datetime
    kind: str
    lessons_delta: int
    money_delta: int
    lesson_price: int
    lessons_after: int
    money_after: int
    note: str | None


class TransferIn(In):
    to_group_id: int
    reason: str | None = Field(default=None, max_length=255)
    # The day the student actually moved; empty = today. May be in the past.
    on: date | None = None

    def need_reason(self) -> str:
        r = (self.reason or "").strip()
        if len(r) < 3:
            from app.core.errors import bad_request
            raise bad_request("Укажите причину перевода")
        return r


class TransferPreview(BaseModel):
    from_group: str | None
    to_group: str
    from_level: str | None
    to_level: str
    same_price: bool
    lessons_before: int
    money_before: int
    old_price: int
    new_price: int
    value: int
    lessons_after: int
    money_after: int
    book_hint: str | None = None


class FreezeIn(In):
    starts_on: date
    ends_on: date
    reason: str | None = Field(default=None, max_length=255)
