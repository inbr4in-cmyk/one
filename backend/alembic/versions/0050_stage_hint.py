"""CRM: what to do on a stage, shown under the column's name (owner, 11.12.2026)

Revision ID: 0050
Revises: 0049

Safe on the live database: one new column in lead_stages; the owner's six texts are written to the sales funnel's
stages that have no text yet. No lead is touched.
"""
import sqlalchemy as sa
from alembic import op

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None

MAIN = "pipeline_id in (select id from pipelines where code = 'main')"
TEXTS = [
    ("code = 'new'", 'Клиент попал в CRM. Немедленно позвони в течение 10 минут. Не дозвонился — переводи в "Недозвон" и ставь задачу.'),
    ("(code = 'no_answer' or name ilike 'Недозвон%')", "Клиенту звонили, но не ответил. Поставь задачу на повторный звонок через 1 день. Максимум 3 попытки, потом в архив."),
    ("code = 'contacted'", "Выясни интерес, определи нужды, предложи пробный. Цель — записать на урок."),
    ("code = 'trial_booked'", "Назначена дата и время. Обязательно отправь подтверждение по WhatsApp."),
    ("code = 'trial_done'", "Клиент пришёл. Внеси фидбэк: понравилось/нет, реакция, комментарии преподавателя. Готов ли к оплате?"),
    ("name ilike 'Принимает%'", 'Дай максимум 2 дня подумать. Используй скрипт "места заканчиваются", предложи бонус за быстрый старт. Поставь задачу связаться.'),
]


def upgrade() -> None:
    op.add_column("lead_stages", sa.Column("hint", sa.String(500), nullable=True))
    for where, text in TEXTS:
        op.get_bind().execute(sa.text(f"update lead_stages set hint = :t where hint is null and archived_at is null and {MAIN} and {where}"), {"t": text})


def downgrade() -> None:
    op.drop_column("lead_stages", "hint")
