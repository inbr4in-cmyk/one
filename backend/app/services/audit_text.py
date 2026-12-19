"""The action log in plain words (owner, 02.12.2026): what was done, to whom, what changed — names, not codes."""
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Branch, Group, Lead, Lesson, Level, Room, Student, User
from app.services.clock import local

ACTIONS = {
    "group.create": "Создана группа", "group.update": "Изменена группа", "group.archive": "Группа завершена (закрыта)",
    "group.restore": "Группа возвращена из завершённых", "group.member_add": "Ученик добавлен в группу",
    "group.member_remove": "Ученик убран из группы", "group.member_since": "Изменена дата «в группе с»",
    "student.create": "Создан ученик", "student.account": "Выдан доступ в кабинет", "task.trial_level": "Итог пробного отправлен админу", "student.password_reset": "Пароль ученика сброшен на дату рождения", "student.update": "Изменены данные ученика", "student.archive": "Ученик удалён (в архив)",
    "student.restore": "Ученик возвращён из архива", "student.transfer": "Ученик переведён в другую группу",
    "student.left": "Ученик отмечен «ушёл»", "student.leave_request": "Запрос на уход ученика", "student.leave_decision": "Решение по уходу ученика",
    "student.freeze": "Заморозка ученика", "student.unfreeze": "Заморозка снята", "student.freeze_started": "Заморозка началась",
    "student.freeze_ended": "Заморозка закончилась", "student.blocked": "Ученик заблокирован за неоплату", "student.branch": "Ученик переведён в другой филиал",
    "student.export": "Выгрузка списка учеников", "student.import": "Импорт учеников", "student.import_balance": "Импорт балансов",
    "student.guardian_add": "Добавлен родитель", "student.guardian_edit": "Изменён родитель", "student.guardian_remove": "Родитель убран",
    "lesson.create": "Создан урок", "lesson.cancel": "Урок отменён", "lesson.delete": "Урок удалён", "lesson.move": "Урок перенесён",
    "lesson.substitute": "Замена учителя на уроке", "lesson.pay_fix": "Исправлена оплата учителю за урок",
    "attendance.mark": "Отмечена посещаемость", "attendance.fix": "Исправлена посещаемость",
    "schedule.rule_add": "Добавлено расписание", "schedule.rule_change": "Изменено расписание", "schedule.rule_end": "Расписание завершено",
    "schedule.backfill": "Созданы прошедшие уроки",
    "payment.create": "Принята оплата", "payment.edit": "Изменена оплата", "payment.delete": "Оплата удалена", "payment.refund": "Возврат оплаты",
    "payroll.approve": "Зарплата утверждена", "payroll.paid": "Зарплата отмечена выплаченной", "payroll.payout": "Выплата зарплаты",
    "payroll.payout_cancel": "Выплата зарплаты отменена", "rates.add": "Изменена ставка", "timesheet.set": "Изменён табель",
    "expense.create": "Добавлен расход", "expense.update": "Изменён расход", "expense.archive": "Расход удалён", "finance.export": "Выгрузка финансов",
    "lead.create": "Создан лид", "lead.update": "Изменён лид", "lead.archive": "Лид удалён (в архив)", "lead.stage": "Лид перемещён на этап",
    "lead.trial": "Лид записан на пробный", "lead.trial_delete": "Удалена запись на пробный", "lead.convert": "Лид стал учеником",
    "lead.event_delete": "Удалена запись из истории лида", "lead.link_student": "Лид привязан к ученику", "lead.restore": "Лид возвращён из архива", "lead.staff": "Лид отмечен как сотрудник", "lead.staff_remove": "Номер убран из списка сотрудников CRM", "lead.lost_reason": "Указана причина отказа",
    "staff.create": "Создан сотрудник", "staff.update": "Изменён сотрудник", "staff.archive": "Сотрудник удалён (в архив)",
    "staff.password_changed": "Сотрудник сменил пароль", "staff.password_reset": "Сотруднику сброшен пароль", "staff.phone_set": "Изменён телефон сотрудника",
    "staff.profile": "Изменён профиль сотрудника", "role.create": "Создана роль", "role.update": "Изменены права роли", "role.archive": "Роль удалена",
    "crm.stage_access": "Изменён доступ к этапам воронки", "settings.update": "Изменена настройка",
    "auth.login": "Вход", "auth.logout": "Выход", "auth.failed": "Неудачная попытка входа", "auth.password_changed": "Смена пароля",
    "task.create": "Создана задача", "task.update": "Изменена задача", "task.archive": "Задача удалена",
    "coins.award": "Начислены коины", "coins.writeoff": "Списаны коины", "book.sell": "Продана книга", "book.writeoff": "Списана книга",
    "book.receive": "Приход книг", "book.transfer": "Перемещение книг", "complaint.create": "Новая жалоба",
    "import.commit": "Импорт из старой CRM", "import.annul_money": "Аннулированы остатки старой CRM",
    "level.create": "Создан уровень", "level.update": "Изменён уровень", "level.archive": "Уровень удалён",
    "room.create": "Создан кабинет", "room.update": "Изменён кабинет", "room.archive": "Кабинет удалён",
    "branch.create": "Создан филиал", "branch.update": "Изменён филиал", "homework.archive": "Домашнее задание удалено",
    "whatsapp.link_start": "Начато подключение WhatsApp", "consent.rules": "Приняты правила платформы", "consent.revoke": "Согласие отозвано",
    "test.create": "Создан тест", "test.update": "Изменён тест", "test.start": "Тест начат", "test.finish": "Тест завершён", "test.marks": "Выставлены оценки за тест",
    "test.result": "Результат теста", "test.plan": "Тест назначен", "test.unplan": "Назначение теста снято", "form.update": "Изменена анкета",
    "form.response_done": "Анкета обработана", "document.publish": "Опубликован документ", "user_doc.add": "Добавлен документ сотрудника",
    "user_doc.accept": "Документ принят сотрудником", "shop.order": "Заказ в магазине", "shop.item_create": "Создан товар", "shop.item_update": "Изменён товар",
    "shop.item_archive": "Товар удалён", "book.create": "Создана книга", "book.update": "Изменена книга", "book.transfer_confirm": "Перемещение книг подтверждено",
    "package.create": "Создан абонемент", "package.edit": "Изменён абонемент", "package.archive": "Абонемент удалён",
    "lead_stage.create": "Создан этап воронки", "lead_stage.update": "Изменён этап воронки", "lead_stage.archive": "Этап воронки удалён",
    "lead_stage.order": "Изменён порядок этапов", "expense_category.create": "Создана статья расходов", "expense_category.update": "Изменена статья расходов",
    "expense_category.archive": "Статья расходов удалена", "homework.create": "Создано домашнее задание", "homework.update": "Изменено домашнее задание",
    "inbox.reply": "Ответ клиенту", "inbox.update": "Изменён чат с клиентом", "inbox.link_student": "Чат привязан к ученику", "level.plan": "Изменён план уровня",
    "chat.monitor_view": "Просмотр чужого чата", "chat.denied": "Отказ в доступе к чату",
    "chat.block": "Заблокировал(а) пользователя в чатах", "kaspi.open": "Перешёл(ла) к оплате через Kaspi", "kaspi.answer": "Ответил(а), оплачено ли через Kaspi", "task.kaspi_result": "Решение по оплате Kaspi", "chat.unblock": "Разблокировал(а) пользователя в чатах", "ads.sync": "Обновлены данные рекламы",
    "auth.session_ended": "Сессия завершена", "auth.sessions_ended_others": "Завершены другие сессии", "security.session_ended": "Сессия сотрудника завершена",
    "auth.active_role": "Смена активной роли", "auth.refresh_reuse": "Повторное использование ключа входа", "auth.test_code": "Вход по тестовому коду",
    "training.course_create": "Создан курс обучения", "training.material_add": "Добавлен материал обучения", "lesson_survey.open": "Открыта оценка урока",
    "lesson_survey.questions": "Изменены вопросы оценки урока",
    "whatsapp.unlink": "WhatsApp отключён", "test.restore": "Тест возвращён", "test.accept_void": "Аннулированный тест засчитан", "user_doc.remove": "Документ сотрудника удалён",
}
# what an owner wants to see at once: something was closed, deleted, cancelled, given back or corrected after the fact
IMPORTANT = {
    "group.archive", "group.restore", "group.member_remove", "student.archive", "student.left", "student.transfer", "student.branch",
    "lesson.cancel", "lesson.delete", "lesson.pay_fix", "attendance.fix", "schedule.rule_end", "schedule.rule_change",
    "payment.delete", "payment.refund", "payment.edit", "payroll.payout_cancel", "expense.archive", "rates.add",
    "lead.archive", "lead.trial_delete", "lead.event_delete", "staff.archive", "staff.password_reset", "role.update", "role.archive",
    "settings.update", "import.annul_money", "coins.writeoff", "book.writeoff", "level.archive", "room.archive", "task.archive",
    "homework.archive", "whatsapp.unlink", "student.freeze", "chat.block",
}
KEYS = {
    "name": "Название", "full_name": "Имя", "phone": "Телефон", "status": "Статус", "kind": "Формат", "capacity": "Мест",
    "teacher_id": "Учитель", "level_id": "Уровень", "room_id": "Кабинет", "branch_id": "Филиал", "group_id": "Группа",
    "student_id": "Ученик", "user_id": "Сотрудник", "amount": "Сумма", "finished_on": "Дата завершения", "members_closed": "Учеников выведено",
    "lessons_cancelled": "Уроков отменено", "students": "Ученики", "from_group": "Из группы", "to_group": "В группу", "reason": "Причина",
    "date": "Дата", "since": "С даты", "until": "По дату", "lessons": "Уроков", "members": "Учеников", "rules": "Расписаний",
    "method": "Способ оплаты", "note": "Комментарий", "stage_id": "Этап", "assignee_id": "Ответственный", "n": "Пришло", "changes": "Отметки",
    "auto": "По правилу", "from": "Было", "to": "Стало", "left_on": "Дата ухода", "joined_on": "В группе с", "starts_at": "Начало", "ends_at": "Конец",
    "cancel_reason": "Причина отмены", "balance": "Баланс", "lessons_left": "Осталось уроков", "price": "Цена", "title": "Название",
}
STATUS = {"present": "пришёл", "absent": "не пришёл", "late": "опоздал", "excused": "уваж.", "active": "активна", "finished": "завершена",
          "recruiting": "набор", "left": "ушёл", "paused": "пауза", "planned": "запланирован", "done": "проведён", "cancelled": "отменён"}
LINKS = {"group": "/groups/{id}", "student": "/students/{id}", "lesson": "/attendance/{id}", "user": "/payroll/staff/{id}"}
_REF = {"teacher_id": User, "user_id": User, "assignee_id": User, "level_id": Level, "room_id": Room, "branch_id": Branch,
        "group_id": Group, "from_group": Group, "to_group": Group, "student_id": Student}
_ENTITY = {"group": Group, "student": Student, "lead": Lead, "user": User, "staff": User}


def _name(obj) -> str | None:
    return getattr(obj, "full_name", None) or getattr(obj, "name", None)


class Names:
    def __init__(self, db: AsyncSession):
        self.db, self.seen = db, {}

    async def of(self, model, ident) -> str | None:
        if not isinstance(ident, int) or isinstance(ident, bool):
            return None
        if (model, ident) not in self.seen:
            self.seen[(model, ident)] = _name(await self.db.get(model, ident))
        return self.seen[(model, ident)]

    async def value(self, key: str, v) -> str:
        if v is None or v == "":
            return "—"
        if key in _REF and (name := await self.of(_REF[key], v)):
            return name
        if isinstance(v, bool):
            return "да" if v else "нет"
        if key == "changes" and isinstance(v, list):
            out = []
            for c in v[:30]:
                who = await self.of(Student, c.get("student_id")) or (await self.of(Lead, c.get("lead_id")) or "пробный")
                out.append(f"{who}: {STATUS.get(c.get('from'), c.get('from') or '—')} → {STATUS.get(c.get('to'), c.get('to'))}")
            return "; ".join(out)
        if isinstance(v, list):
            return ", ".join(str(x) for x in v[:40])
        if isinstance(v, dict):
            return ", ".join(f"{KEYS.get(k, k)}: {await self.value(k, x)}" for k, x in list(v.items())[:12])
        if isinstance(v, str):
            if v in STATUS:
                return STATUS[v]
            try:
                return f"{date.fromisoformat(v):%d.%m.%Y}" if len(v) == 10 else f"{local(datetime.fromisoformat(v)):%d.%m.%Y %H:%M}" if "T" in v else v
            except ValueError:
                return v
        return str(v)

    async def subject(self, r: AuditLog) -> str | None:
        if not r.entity_id:
            return None
        if r.entity in _ENTITY:
            return await self.of(_ENTITY[r.entity], r.entity_id)
        if r.entity == "lesson":
            lesson = await self.db.get(Lesson, r.entity_id)
            if lesson is None:
                return None
            group = await self.of(Group, lesson.group_id) if lesson.group_id else "Support-урок" if lesson.is_support else "индивидуальный урок"
            return f"{group}, {local(lesson.starts_at):%d.%m.%Y %H:%M}"
        return None


async def describe(db: AsyncSession, rows: list[AuditLog]) -> dict[int, dict]:
    names, out = Names(db), {}
    for r in rows:
        before, after = r.before or {}, r.after or {}
        changes = []
        for k in dict.fromkeys([*before, *after]):
            b, a = before.get(k), after.get(k)
            if k in before and k in after and b == a:
                continue
            changes.append({"key": KEYS.get(k, k), "before": await names.value(k, b) if k in before else None,
                            "after": await names.value(k, a) if k in after else None})
        out[r.id] = {"title": ACTIONS.get(r.action, r.action), "subject": await names.subject(r), "important": r.action in IMPORTANT,
                     "link": LINKS[r.entity].format(id=r.entity_id) if r.entity in LINKS and r.entity_id else None, "changes": changes}
    return out
