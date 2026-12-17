"""Инлайн-клавиатуры."""
from datetime import date, timedelta

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

# Обновить импорт:
from app.bot.callbacks import (
    AnnouncePick,
    AnnounceStep,
    AnnounceTask,
    AnnounceWeek,
    Menu,
    Pick,
    ReportStep,
    SchedulePreset,
    Step,
    Week,
    Role,
    NoteItemCb,
    NoteMenu,
    ContactItemCb,
    ContactKindCb,
    ContactListCb,
    ContactPickUserCb,
    ContactRoleCb,
)
from app.crm.calendar import WEEKDAYS, WEEKDAYS_SHORT




def _button(text, callback_data) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=callback_data.pack())


def _markup(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(row) for row in rows])


CANCEL = _button("✖ Отмена", Step(action="cancel"))


def auth_menu() -> InlineKeyboardMarkup:
    return _markup([_button("🔐 Войти в кабинет", Menu(action="login"))])


def role_menu() -> InlineKeyboardMarkup:
    return _markup(
        [
            _button("👨‍🏫 Тьютор", Role(value="tutor")),
            _button("🧑‍💻 Ассистент", Role(value="assistant")),
        ]
    )

def cancel_menu() -> InlineKeyboardMarkup:
    return _markup([CANCEL])

def main_menu(role: str | None = "tutor", is_admin: bool = False) -> InlineKeyboardMarkup:
    report_row = [_button("📊 Сгенерировать отчёт", Menu(action="report"))]
    if role != "assistant":
        report_row.append(_button("📣 Сгенерировать анонс", Menu(action="announce")))
    rows = [
        [
            _button("📌 Ближайший урок", Menu(action="next_lesson")),
            _button("📅 Ближайшая неделя", Menu(action="week")),
        ],
        [
            _button("✍️ Провести урок", Menu(action="done")),
            _button("📝 Заметки", Menu(action="notes")),
        ],
        report_row,
    ]
    if is_admin:
        rows.append([_button("📇 Контакт-листы", Menu(action="contacts"))])
    rows.append([
        _button("👤 Сменить роль", Menu(action="role")),
        _button("🚪 Выйти из аккаунта", Menu(action="logout")),
    ])
    return _markup(*rows)

def contact_lists_menu(lists: list) -> InlineKeyboardMarkup:
    kind_icons = {"assistants": "🧑‍💻", "tutors": "👨‍🏫", "custom": "📁"}
    rows = []
    for cl in lists:
        icon = kind_icons.get(cl.kind, "📁")
        label = f"{icon} {cl.name} ({cl.items_count})"
        rows.append([_button(label[:60], ContactListCb(action="view", list_id=cl.id, page=0))])
    rows.append([_button("➕ Создать список", ContactListCb(action="new"))])
    rows.append([_button("🏠 Меню", Menu(action="menu"))])
    return _markup(*rows)


def contact_list_kind_menu() -> InlineKeyboardMarkup:
    return _markup(
        [
            _button("🧑‍💻 Ассистенты", ContactKindCb(kind="assistants")),
            _button("👨‍🏫 Тьюторы", ContactKindCb(kind="tutors")),
        ],
        [_button("📁 Общий / свой список", ContactKindCb(kind="custom"))],
        [_button("✖ Отмена", ContactListCb(action="cancel"))],
    )


def contact_list_items_menu(list_id: int, items: list, page: int, total_pages: int) -> InlineKeyboardMarkup:
    rows = []
    for item in items:
        role_icon = "👨‍🏫" if item.role == "tutor" else "🧑‍💻"
        warn = "" if item.effective_tg_id else " ⚠️"
        if item.crm_name and item.crm_name.lower() != item.label.lower():
            text = f"{role_icon} {item.label} • {item.crm_name}{warn}"
        else:
            text = f"{role_icon} {item.label}{warn}"
        rows.append([
            _button(
                text[:60],
                ContactItemCb(action="view", list_id=list_id, item_id=item.id, page=page),
            )
        ])

    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(_button("◀ Назад", ContactListCb(action="view", list_id=list_id, page=page - 1)))
        if page + 1 < total_pages:
            nav.append(_button("Вперёд ▶", ContactListCb(action="view", list_id=list_id, page=page + 1)))
        if nav:
            rows.append(nav)

    rows.append([
        _button("➕ Вручную", ContactListCb(action="add", list_id=list_id, page=page)),
        _button("👥 Из бота", ContactListCb(action="add_from_bot", list_id=list_id, page=page)),
    ])
    rows.append([
        _button("✏️ Переименовать", ContactListCb(action="rename", list_id=list_id, page=page)),
        _button("🗑 Удалить список", ContactListCb(action="delete", list_id=list_id, page=page)),
    ])
    rows.append([_button("◀ К спискам", ContactListCb(action="lists"))])
    return _markup(*rows)


def contact_pick_bot_users_menu(list_id: int, users: list, page: int, total_pages: int) -> InlineKeyboardMarkup:
    rows = []
    for u in users:
        role_icon = "👨‍🏫" if u.role == "tutor" else ("🧑‍💻" if u.role == "assistant" else "👤")
        name = u.crm_name or u.tg_full_name or str(u.user_id)
        uname = f" (@{u.tg_username})" if u.tg_username else ""
        label = f"{role_icon} {name}{uname}"
        rows.append([
            _button(
                label[:60],
                ContactPickUserCb(list_id=list_id, target_user_id=u.user_id, page=page),
            )
        ])

    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(_button("◀ Назад", ContactListCb(action="add_from_bot", list_id=list_id, page=page - 1)))
        if page + 1 < total_pages:
            nav.append(_button("Вперёд ▶", ContactListCb(action="add_from_bot", list_id=list_id, page=page + 1)))
        if nav:
            rows.append(nav)

    rows.append([_button("◀ К списку", ContactListCb(action="view", list_id=list_id, page=0))])
    return _markup(*rows)


def contact_role_menu(list_id: int = 0, page: int = 0) -> InlineKeyboardMarkup:
    return _markup(
        [
            _button("👨‍🏫 Тьютор", ContactRoleCb(role="tutor")),
            _button("🧑‍💻 Ассистент", ContactRoleCb(role="assistant")),
        ],
        [_button("✖ Отмена", ContactListCb(action="cancel", list_id=list_id, page=page))],
    )


def contact_skip_crm_menu(list_id: int, page: int = 0) -> InlineKeyboardMarkup:
    return _markup(
        [_button("⏭ Пропустить", ContactListCb(action="skip_crm", list_id=list_id, page=page))],
        [_button("✖ Отмена", ContactListCb(action="cancel", list_id=list_id, page=page))],
    )


def contact_edit_crm_menu(list_id: int, item_id: int, page: int = 0) -> InlineKeyboardMarkup:
    return _markup(
        [_button("🧹 Очистить имя в CRM", ContactItemCb(action="clear_crm", list_id=list_id, item_id=item_id, page=page))],
        [_button("✖ Отмена", ContactListCb(action="cancel", list_id=list_id, page=page))],
    )


def contact_cancel_menu(list_id: int = 0, page: int = 0) -> InlineKeyboardMarkup:
    return _markup([_button("✖ Отмена", ContactListCb(action="cancel", list_id=list_id, page=page))])


def contact_item_detail_menu(item, page: int = 0) -> InlineKeyboardMarkup:
    lid = item.list_id
    iid = item.id
    return _markup(
        [
            _button("✏️ Короткое имя", ContactItemCb(action="edit_label", list_id=lid, item_id=iid, page=page)),
            _button("✏️ Имя в CRM", ContactItemCb(action="edit_crm", list_id=lid, item_id=iid, page=page)),
        ],
        [
            _button("👤 Сменить роль", ContactItemCb(action="edit_role", list_id=lid, item_id=iid, page=page)),
            _button("🆔 Telegram ID", ContactItemCb(action="edit_tg", list_id=lid, item_id=iid, page=page)),
        ],
        [_button("🗑 Удалить из списка", ContactItemCb(action="delete", list_id=lid, item_id=iid, page=page))],
        [_button("◀ К списку", ContactListCb(action="view", list_id=lid, page=page))],
    )



def week_menu(monday: date) -> InlineKeyboardMarkup:
    previous, following = monday - timedelta(weeks=1), monday + timedelta(weeks=1)
    return _markup(
        [_button("◀ Предыдущая", Week(monday=previous.isoformat())),
         _button("Следующая ▶", Week(monday=following.isoformat()))],
        [_button("🏠 Меню", Menu(action="menu"))],
    )


def lessons_menu(lessons: list[dict]) -> InlineKeyboardMarkup:
    rows = []
    for index, lesson in enumerate(lessons):
        day = date.fromisoformat(lesson["date"])
        label = f"{WEEKDAYS[day.weekday()][:2]} {day:%d.%m} {lesson['time']} {lesson['group']}"
        rows.append([_button(label[:60], Pick(index=index))])
    rows.append([CANCEL])
    return _markup(*rows)


def bonus_step() -> InlineKeyboardMarkup:
    return _markup(
        [_button("🚫 Отсутствует", Step(action="absent")),
         _button("⏭ Не менять", Step(action="skip"))],
        [CANCEL],
    )


def reason_step() -> InlineKeyboardMarkup:
    return _markup(
        [_button("Уважительная", Step(action="excused")),
         _button("Неуважительная", Step(action="unexcused"))],
        [CANCEL],
    )


def skip_step() -> InlineKeyboardMarkup:
    return _markup([_button("⏭ Пропустить", Step(action="skip"))], [CANCEL])


def review_step(allow_save: bool, allow_schedule: bool = True) -> InlineKeyboardMarkup:
    rows = []
    if allow_save:
        rows.append([_button("💾 Сохранить сейчас", Step(action="save"))])
    if allow_schedule:
        rows.append([_button("⏰ Отложить отправку", Step(action="schedule"))])
    rows.append([_button("🏠 Завершить", Step(action="finish"))])
    return _markup(*rows)


REPORT_CANCEL = _button("✖ Отмена", ReportStep(action="cancel"))


def report_absent_step(allow_skip_lesson: bool = False) -> InlineKeyboardMarkup:
    rows = [[_button("⏭ Пропустить («-»)", ReportStep(action="skip"))]]
    if allow_skip_lesson:
        rows.append([_button("🗑 Не включать урок", ReportStep(action="skip_lesson"))])
    rows.append([REPORT_CANCEL])
    return _markup(*rows)


def report_news_step() -> InlineKeyboardMarkup:
    return _markup(
        [_button("⏭ Пропустить («-»)", ReportStep(action="skip"))],
        [_button("🗑 Не включать урок", ReportStep(action="skip_lesson"))],
        [REPORT_CANCEL],
    )


def report_comment_step() -> InlineKeyboardMarkup:
    return _markup(
        [_button("⏭ Пропустить («-»)", ReportStep(action="skip"))],
        [REPORT_CANCEL],
    )


def report_confirm_step() -> InlineKeyboardMarkup:
    return _markup(
        [_button("✅ Да, отправить", ReportStep(action="send"))],
        [_button("📝 Отредактировать текст", ReportStep(action="edit_text"))],
        [_button("✏️ Заполнить заново", ReportStep(action="restart"))],
        [REPORT_CANCEL],
    )


def report_edit_step() -> InlineKeyboardMarkup:
    return _markup(
        [_button("◀ Назад к проверке", ReportStep(action="back_confirm"))],
        [REPORT_CANCEL],
    )


def report_cancel_menu() -> InlineKeyboardMarkup:
    return _markup([REPORT_CANCEL])

ANNOUNCE_CANCEL = _button("✖ Отмена", AnnounceStep(action="cancel"))

def announce_hub_menu(pending_count: int) -> InlineKeyboardMarkup:
    list_label = f"📋 Запланированные ({pending_count})" if pending_count else "📋 Запланированные"
    return _markup(
        [_button("➕ Новый анонс к уроку", AnnounceStep(action="new"))],
        [_button(list_label, AnnounceStep(action="list"))],
        [_button("🏠 Меню", Menu(action="menu"))],
    )


def announce_lessons_menu(monday: date, lessons: list[dict]) -> InlineKeyboardMarkup:
    previous, following = monday - timedelta(weeks=1), monday + timedelta(weeks=1)
    rows = []
    for index, lesson in enumerate(lessons):
        day = date.fromisoformat(lesson["date"])
        label = f"{WEEKDAYS_SHORT[day.weekday()]} {day:%d.%m} {lesson['time']} {lesson['group']}"
        rows.append([_button(label[:60], AnnouncePick(index=index))])
    rows.append([
        _button("◀ Предыдущая", AnnounceWeek(monday=previous.isoformat())),
        _button("Следующая ▶", AnnounceWeek(monday=following.isoformat())),
    ])
    rows.append([ANNOUNCE_CANCEL])
    return _markup(*rows)


def announce_cancel_menu() -> InlineKeyboardMarkup:
    return _markup([ANNOUNCE_CANCEL])


def announce_topic_step() -> InlineKeyboardMarkup:
    return _markup(
        [_button("⏭ Пропустить", AnnounceStep(action="skip_topic"))],
        [ANNOUNCE_CANCEL],
    )


def announce_delivery_step() -> InlineKeyboardMarkup:
    return _markup(
        [_button("📤 Отправить сейчас", AnnounceStep(action="send_now"))],
        [_button("⏰ Отложить отправку", AnnounceStep(action="schedule"))],
        [ANNOUNCE_CANCEL],
    )


def schedule_time_menu(cancel_for_announce: bool = True, include_back_review: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [
            _button("Через 15 мин", SchedulePreset(preset="+15m")),
            _button("Через 1 час", SchedulePreset(preset="+1h")),
        ],
        [
            _button("Сегодня 18:00", SchedulePreset(preset="today18")),
            _button("Завтра 10:00", SchedulePreset(preset="tomorrow10")),
        ],
    ]
    if include_back_review:
        rows.append([_button("◀ Назад к проверке", Step(action="back_review"))])
    rows.append([ANNOUNCE_CANCEL if cancel_for_announce else CANCEL])
    return _markup(*rows)


def after_schedule_menu() -> InlineKeyboardMarkup:
    return _markup(
        [_button("📋 Запланированные", AnnounceStep(action="list"))],
        [_button("🏠 Меню", Menu(action="menu"))],
    )


def scheduled_list_menu(tasks: list) -> InlineKeyboardMarkup:
    rows = []
    for task in tasks:
        icon = "✍️" if task.source == "lesson_done" else "📣"
        when = task.run_at.strftime("%d.%m %H:%M")
        label = f"{icon} {when} • {task.lesson_title}"
        rows.append([_button(label[:60], AnnounceTask(task_id=task.id, action="view"))])
    rows.append([_button("➕ Новый анонс", AnnounceStep(action="new"))])
    rows.append([_button("🏠 Меню", Menu(action="menu"))])
    return _markup(*rows)


def scheduled_task_menu(task_id: int) -> InlineKeyboardMarkup:
    return _markup(
        [_button("🕒 Перенести время", AnnounceTask(task_id=task_id, action="reschedule"))],
        [_button("🗑 Отменить отправку", AnnounceTask(task_id=task_id, action="cancel"))],
        [_button("◀ К списку", AnnounceStep(action="back_list"))],
    )


def notes_list_menu(notes: list, is_admin: bool, page: int, total_pages: int) -> InlineKeyboardMarkup:
    rows = []
    for note in notes:
        status_icon = "✅" if note.done else "⬜️"
        prefix = f"📢{status_icon} " if note.is_global else f"{status_icon} "
        preview = " ".join(note.text.split())
        if len(preview) > 45:
            preview = preview[:44] + "…"
        rows.append([_button(f"{prefix}{preview}", NoteItemCb(note_id=note.id, action="view", page=page))])

    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(_button("◀ Назад", NoteMenu(action="list", page=page - 1)))
        if page + 1 < total_pages:
            nav.append(_button("Вперёд ▶", NoteMenu(action="list", page=page + 1)))
        if nav:
            rows.append(nav)

    create_row = [_button("➕ Новая заметка", NoteMenu(action="new", page=page))]
    if is_admin:
        create_row.append(_button("📢 Для всех", NoteMenu(action="new_global", page=page)))
    rows.append(create_row)
    rows.append([_button("🏠 Меню", Menu(action="menu"))])
    return _markup(*rows)


def note_detail_menu(note, is_admin: bool, page: int) -> InlineKeyboardMarkup:
    toggle_label = "↩️ Вернуть в активные" if note.done else "✅ Отметить выполненной"
    rows = [
        [_button(toggle_label, NoteItemCb(note_id=note.id, action="toggle", page=page))],
    ]
    can_edit = (not note.is_global) or is_admin
    if can_edit:
        rows.append([_button("✏️ Изменить", NoteItemCb(note_id=note.id, action="edit", page=page))])

    if note.is_global and not is_admin:
        delete_label = "🙈 Скрыть у себя"
    elif note.is_global and is_admin:
        delete_label = "🗑 Удалить для всех"
    else:
        delete_label = "🗑 Удалить"
    rows.append([_button(delete_label, NoteItemCb(note_id=note.id, action="delete", page=page))])
    rows.append([_button("◀ К заметкам", NoteMenu(action="list", page=page))])
    return _markup(*rows)


def notes_cancel_menu(page: int = 0) -> InlineKeyboardMarkup:
    return _markup([_button("✖ Отмена", NoteMenu(action="cancel", page=page))])
