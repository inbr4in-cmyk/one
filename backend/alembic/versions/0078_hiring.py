"""«Найм» (owner's ТЗ 24.12.2026): vacancies, the hiring funnel, candidates, interviews, HR documents, the trainee role.

Revision ID: 0078
Revises: 0077

Safe on the live database: new empty tables, one new nullable column (users.intern_role), the funnel stages, the role
«Стажёр» and the rights of the new module «Найм». No existing row changes.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0078"
down_revision = "0077"
branch_labels = None
depends_on = None

STAGES = [
    ("new", "Новый отклик", 24, "work", False), ("screen", "Отбор резюме", 24, "work", False),
    ("interview_set", "Собеседование назначено", None, "work", False), ("interview_done", "Собеседование проведено", 24, "work", False),
    ("demo", "Пробный урок и тест", 72, "work", True), ("decision", "Решение", 48, "work", False),
    ("intern", "Стажировка", None, "work", False), ("hired", "Принят", None, "won", False),
    ("rejected", "Отказ", None, "lost", False), ("reserve", "Кадровый резерв", None, "reserve", False),
]


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())]


def _fk(name, target, nullable=True):
    return sa.Column(name, sa.BigInteger, sa.ForeignKey(target, ondelete="RESTRICT"), nullable=nullable, index=True)


def _arch():
    return sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True)


def upgrade() -> None:
    op.add_column("users", sa.Column("intern_role", sa.String(64), nullable=True))
    op.create_table(
        "hire_stages", sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("code", sa.String(32), nullable=False, unique=True), sa.Column("name", sa.String(120), nullable=False),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"), sa.Column("hang_hours", sa.Integer, nullable=True),
        sa.Column("kind", sa.String(12), nullable=False, server_default="work"),
        sa.Column("teacher_only", sa.Boolean, nullable=False, server_default=sa.false()), *_ts(), _arch(),
    )
    op.create_table(
        "hire_vacancies", sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("title", sa.String(255), nullable=False), _fk("role_id", "roles.id"),
        sa.Column("branch_ids", JSONB, nullable=False, server_default="[]"),
        sa.Column("headcount", sa.Integer, nullable=False, server_default="1"), sa.Column("need_by", sa.Date, nullable=True),
        sa.Column("employment", sa.String(255)), sa.Column("schedule", sa.String(255)),
        sa.Column("pay_scheme", sa.String(8), nullable=False, server_default="rates"),
        sa.Column("salary", sa.Integer, nullable=False, server_default="0"), sa.Column("salary_text", sa.String(255)),
        sa.Column("requirements", sa.Text), sa.Column("duties", sa.Text), sa.Column("conditions", sa.Text),
        sa.Column("ad_ru", sa.Text), sa.Column("ad_kk", sa.Text), _fk("owner_id", "users.id"),
        sa.Column("interviewer_ids", JSONB, nullable=False, server_default="[]"), sa.Column("form_code", sa.String(255)),
        sa.Column("course_ids", JSONB, nullable=False, server_default="[]"), _fk("mentor_id", "users.id"),
        sa.Column("intern_days", sa.Integer, nullable=False, server_default="5"),
        sa.Column("hh_publish", sa.Boolean, nullable=False, server_default=sa.false()), sa.Column("hh_url", sa.String(255)),
        sa.Column("status", sa.String(12), nullable=False, server_default="draft"),
        sa.Column("opened_at", sa.DateTime(timezone=True)), sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.Integer), *_ts(), _arch(),
    )
    op.create_table(
        "hire_candidates", sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("full_name", sa.String(255), nullable=False), sa.Column("phone", sa.String(32), index=True),
        sa.Column("email", sa.String(255)), sa.Column("birth_date", sa.Date), sa.Column("district", sa.String(255)),
        sa.Column("languages", JSONB, nullable=False, server_default="[]"),
        sa.Column("english_claimed", sa.String(255)), sa.Column("english_test", sa.String(255)),
        sa.Column("education", JSONB, nullable=False, server_default="[]"),
        sa.Column("experience", JSONB, nullable=False, server_default="[]"), sa.Column("certificates", sa.Text),
        sa.Column("salary_expect", sa.String(255)), sa.Column("schedule_pref", sa.String(255)), sa.Column("ready_from", sa.Date),
        sa.Column("consent_at", sa.DateTime(timezone=True)), sa.Column("consent_source", sa.String(255)),
        _fk("vacancy_id", "hire_vacancies.id"), _fk("branch_id", "branches.id"),
        sa.Column("source", sa.String(16), nullable=False, server_default="self"), _fk("referrer_id", "users.id"),
        _fk("owner_id", "users.id"), _fk("stage_id", "hire_stages.id", nullable=False),
        sa.Column("stage_changed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("hang_noted_at", sa.DateTime(timezone=True)), sa.Column("tags", JSONB, nullable=False, server_default="[]"),
        sa.Column("lost_reason", sa.String(255)), sa.Column("lost_note", sa.Text), _fk("reserve_role_id", "roles.id"),
        sa.Column("offer", JSONB), _fk("user_id", "users.id"), _fk("mentor_id", "users.id"),
        sa.Column("intern_from", sa.Date), sa.Column("intern_until", sa.Date), sa.Column("intern_result", sa.Text),
        sa.Column("hire_data", JSONB, nullable=False, server_default="{}"), sa.Column("hired_at", sa.DateTime(timezone=True)),
        sa.Column("employment_status", sa.String(255)), sa.Column("score", sa.Float), *_ts(), _arch(),
    )
    op.create_table(
        "hire_events", sa.Column("id", sa.BigInteger, primary_key=True), _fk("candidate_id", "hire_candidates.id", False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False), sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("text", sa.Text), sa.Column("actor_id", sa.Integer), sa.Column("meta", JSONB, nullable=False, server_default="{}"),
    )
    op.create_table(
        "hire_files", sa.Column("id", sa.BigInteger, primary_key=True), _fk("candidate_id", "hire_candidates.id", False),
        sa.Column("file_key", sa.String(80), nullable=False), sa.Column("name", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False, server_default="resume"), sa.Column("created_by", sa.Integer), *_ts(),
    )
    op.create_table(
        "hire_interviews", sa.Column("id", sa.BigInteger, primary_key=True), _fk("candidate_id", "hire_candidates.id", False),
        sa.Column("kind", sa.String(12), nullable=False, server_default="interview"),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("minutes", sa.Integer, nullable=False, server_default="45"), _fk("branch_id", "branches.id"),
        _fk("room_id", "rooms.id"), sa.Column("online_url", sa.String(255)),
        sa.Column("interviewer_ids", JSONB, nullable=False, server_default="[]"),
        sa.Column("status", sa.String(12), nullable=False, server_default="planned"),
        sa.Column("reminded", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("asked_form", sa.Boolean, nullable=False, server_default=sa.false()), sa.Column("created_by", sa.Integer), *_ts(),
    )
    op.create_table(
        "hire_scores", sa.Column("id", sa.BigInteger, primary_key=True), _fk("interview_id", "hire_interviews.id", False),
        _fk("candidate_id", "hire_candidates.id", False), _fk("user_id", "users.id", False), sa.Column("form_code", sa.String(255)),
        sa.Column("answers", JSONB, nullable=False, server_default="[]"), sa.Column("total", sa.Float, nullable=False, server_default="0"),
        sa.Column("verdict", sa.String(8), nullable=False, server_default="maybe"), sa.Column("comment", sa.Text), *_ts(),
        sa.UniqueConstraint("interview_id", "user_id"),
    )
    op.create_table(
        "hr_documents", sa.Column("id", sa.BigInteger, primary_key=True), sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("number", sa.String(32), nullable=False), sa.Column("seq", sa.Integer, nullable=False, server_default="0"),
        sa.Column("year", sa.Integer, nullable=False, server_default="0"), sa.Column("doc_date", sa.Date),
        _fk("user_id", "users.id"), _fk("candidate_id", "hire_candidates.id"), _fk("branch_id", "branches.id"),
        sa.Column("status", sa.String(12), nullable=False, server_default="waiting"),
        sa.Column("data", JSONB, nullable=False, server_default="{}"), sa.Column("scan_path", sa.String(255)),
        sa.Column("scan_name", sa.String(255)), sa.Column("void_reason", sa.Text), sa.Column("signed_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.Integer), *_ts(), sa.UniqueConstraint("kind", "number"),
    )
    stages = sa.table("hire_stages", sa.column("code"), sa.column("name"), sa.column("sort"), sa.column("hang_hours"),
                      sa.column("kind"), sa.column("teacher_only"))
    op.bulk_insert(stages, [dict(code=c, name=n, sort=i, hang_hours=h, kind=k, teacher_only=t) for i, (c, n, h, k, t) in enumerate(STAGES)])
    # the trainee role: only his training, his tasks and the staff chat
    op.execute("""
        INSERT INTO roles (name, code, is_system, coin_limit, created_at, updated_at)
        SELECT 'Стажёр', 'intern', false, 0, now(), now() WHERE NOT EXISTS (SELECT 1 FROM roles WHERE code = 'intern')
          AND EXISTS (SELECT 1 FROM roles WHERE code = 'owner')  -- a fresh database gets its roles from the seed""")
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, p.m, p.a, 'own' FROM roles r,
          (VALUES ('training','view'), ('tasks','view'), ('chats','use'), ('chats','message_staff')) AS p(m, a)
        WHERE r.code = 'intern' ON CONFLICT (role_id, module, action) DO NOTHING""")
    # «Найм»: the owner everything; the methodist leads the hiring (offer only after the owner's approval); branch admins their branch
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'hiring', a, 'network' FROM roles r,
          unnest(ARRAY['view','edit','vacancies','decide','hire','docs','pii']) a
        WHERE r.code = 'owner' ON CONFLICT (role_id, module, action) DO NOTHING""")
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'hiring', a, 'network' FROM roles r, unnest(ARRAY['view','edit','vacancies','decide']) a
        WHERE lower(r.name) LIKE '%методист%' AND r.archived_at IS NULL ON CONFLICT (role_id, module, action) DO NOTHING""")
    op.execute("""
        INSERT INTO role_permissions (role_id, module, action, scope)
        SELECT r.id, 'hiring', a, 'branch' FROM roles r, unnest(ARRAY['view','edit','decide']) a
        WHERE r.code = 'branch_admin' ON CONFLICT (role_id, module, action) DO NOTHING""")


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE module = 'hiring'")
    for t in ("hr_documents", "hire_scores", "hire_interviews", "hire_files", "hire_events", "hire_candidates", "hire_vacancies", "hire_stages"):
        op.drop_table(t)
    op.drop_column("users", "intern_role")
