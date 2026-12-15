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


def main_menu(role: str | None = "tutor") -> InlineKeyboardMarkup:
    report_row = [_button("📊 Сгенерировать отчёт", Menu(action="report"))]
    if role != "assistant":
        report_row.append(_button("📣 Сгенерировать анонс", Menu(action="announce")))
    return _markup(
        [
            _button("📌 Ближайший урок", Menu(action="next_lesson")),
            _button("📅 Ближайшая неделя", Menu(action="week")),
        ],
        [_button("✍️ Провести урок", Menu(action="done"))],
        report_row,
        [
            _button("👤 Сменить роль", Menu(action="role")),
            _button("🚪 Выйти из аккаунта", Menu(action="logout")),
        ],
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
