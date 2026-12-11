"""Инлайн-клавиатуры."""
from datetime import date, timedelta

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.bot.callbacks import Menu, Pick, ReportStep, Step, Week
from app.crm.calendar import WEEKDAYS


def _button(text, callback_data) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=callback_data.pack())


def _markup(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(row) for row in rows])


CANCEL = _button("✖ Отмена", Step(action="cancel"))


def auth_menu() -> InlineKeyboardMarkup:
    return _markup([_button("🔐 Войти в кабинет", Menu(action="login"))])


def cancel_menu() -> InlineKeyboardMarkup:
    return _markup([CANCEL])


def main_menu() -> InlineKeyboardMarkup:
    return _markup(
        [
            _button("📌 Ближайший урок", Menu(action="next_lesson")),
            _button("📅 Ближайшая неделя", Menu(action="week")),
        ],
        [_button("✍️ Провести урок", Menu(action="done"))],
        [
            _button("📊 Сгенерировать отчёт", Menu(action="report")),
            _button("📣 Сгенерировать анонс", Menu(action="announce")),
        ],
        [_button("🚪 Выйти из аккаунта", Menu(action="logout"))],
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


def review_step(allow_save: bool) -> InlineKeyboardMarkup:
    rows = []
    if allow_save:
        rows.append([_button("💾 Сохранить", Step(action="save"))])
    rows.append([_button("🏠 Завершить", Step(action="finish"))])
    return _markup(*rows)

REPORT_CANCEL = _button("✖ Отмена", ReportStep(action="cancel"))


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
