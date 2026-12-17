"""Общие функции обработчиков."""
import logging
from contextlib import suppress

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery

from app.bot.keyboards import auth_menu, main_menu
from app.config import get_settings
from app.crm.auth import LoginRequired
from app.crm.browser import SessionExpired
from app.services.browser_worker import BrowserWorker

log = logging.getLogger(__name__)

ROLE_PROMPT_TEXT = "Кто вы? Выберите свою роль:"
AUTH_REQUIRED_TEXT = "Для начала работы нужно войти в личный кабинет CRM."
LOGIN_REQUIRED_TEXT = "Сессия в CRM истекла. Нажмите кнопку ниже, чтобы войти заново."
SESSION_EXPIRED_TEXT = "Вкладка закрылась из-за неактивности (40 минут). Попробуйте ещё раз."
ERROR_TEXT = "Не удалось выполнить действие, подробности в консоли"


async def show(callback: CallbackQuery, text, keyboard) -> None:
    """Меняет текст и кнопки сообщения, под которым нажали кнопку."""
    with suppress(TelegramBadRequest):  # текст мог не измениться
        await callback.message.edit_text(text, reply_markup=keyboard)


async def strip_keyboard(callback: CallbackQuery) -> None:
    with suppress(TelegramBadRequest):
        await callback.message.edit_reply_markup(reply_markup=None)


async def load(callback: CallbackQuery, worker: BrowserWorker, func, *args, role: str | None = None):
    """Запускает Selenium-функцию и показывает ошибку. При ошибке возвращает None."""
    await callback.answer()
    await show(callback, "⏳ Загружаю расписание...", None)
    try:
        return await worker.run(func, *args)
    except LoginRequired:
        await show(callback, LOGIN_REQUIRED_TEXT, auth_menu())
        return None
    except SessionExpired:
        error = SESSION_EXPIRED_TEXT
    except Exception:
        log.exception("Не удалось получить расписание")
        error = ERROR_TEXT
    admin_id = get_settings().admin_id
    is_admin = bool(admin_id and callback.from_user and callback.from_user.id == admin_id)
    await show(callback, error, main_menu(role, is_admin))
    return None
