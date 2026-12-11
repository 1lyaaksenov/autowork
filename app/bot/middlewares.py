"""Мидлвари доступа: пометка администратора и проверка авторизации в CRM."""
from aiogram import BaseMiddleware
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot.callbacks import Menu
from app.bot.helpers import AUTH_REQUIRED_TEXT, show
from app.bot.keyboards import auth_menu
from app.crm.cookie_store import has_user_cookies


class UserContextMiddleware(BaseMiddleware):
    """Прокидывает user_id и флаг is_admin во все обработчики."""

    def __init__(self, admin_id: int | None) -> None:
        self.admin_id = admin_id

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        if user is None:
            return None
        data["user_id"] = user.id
        data["is_admin"] = self.admin_id is not None and user.id == self.admin_id
        return await handler(event, data)


class AuthRequiredMiddleware(BaseMiddleware):
    """Незарегистрированным пользователям предлагает сначала войти в личный кабинет."""

    _ALLOWED_COMMANDS = {"/start", "/login", "/logout"}
    _ALLOWED_CALLBACKS = {Menu(action="login").pack(), Menu(action="logout").pack()}

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        if user is None:
            return None

        if has_user_cookies(user.id):
            return await handler(event, data)

        if isinstance(event, Message) and event.text:
            cmd = event.text.split()[0].split("@")[0].lower()
            if cmd in self._ALLOWED_COMMANDS:
                return await handler(event, data)

        if isinstance(event, CallbackQuery) and event.data in self._ALLOWED_CALLBACKS:
            return await handler(event, data)

        state: FSMContext | None = data.get("state")
        if state is not None:
            current = await state.get_state()
            if current and current.startswith("Auth:"):
                return await handler(event, data)

        if isinstance(event, CallbackQuery):
            await event.answer()
            await show(event, AUTH_REQUIRED_TEXT, auth_menu())
        elif isinstance(event, Message):
            await event.answer(AUTH_REQUIRED_TEXT, reply_markup=auth_menu())
        return None
