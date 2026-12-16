"""Мидлвари доступа: контекст пользователя, выбор роли и проверка авторизации в CRM."""
from aiogram import BaseMiddleware
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot.callbacks import Menu
from app.bot.helpers import AUTH_REQUIRED_TEXT, ROLE_PROMPT_TEXT, show
from app.bot.keyboards import auth_menu, role_menu
from app.crm.cookie_store import has_user_cookies
from app.services.user_role_store import get_user_role


class UserContextMiddleware(BaseMiddleware):
    """Прокидывает user_id, is_admin и user_role во все обработчики."""

    def __init__(self, admin_id: int | None, notes_store=None) -> None:
        self.admin_id = admin_id
        self.notes_store = notes_store

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        if user is None:
            return None
        if self.notes_store is not None:
            self.notes_store.register_user(user.id)
        data["user_id"] = user.id
        data["is_admin"] = self.admin_id is not None and user.id == self.admin_id
        data["user_role"] = get_user_role(user.id)
        return await handler(event, data)


class AuthRequiredMiddleware(BaseMiddleware):
    """Проверяет выбор роли и наличие сохранённой авторизации в CRM."""

    _ALLOWED_COMMANDS = {"/start", "/login", "/logout", "/role"}
    _ALLOWED_CALLBACKS = {
        Menu(action="login").pack(),
        Menu(action="logout").pack(),
        Menu(action="role").pack(),
    }

    @staticmethod
    def _is_role_callback(event) -> bool:
        return isinstance(event, CallbackQuery) and bool(event.data and event.data.startswith("role:"))

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        if user is None:
            return None

        if self._is_role_callback(event):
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

        role = data.get("user_role")
        if role is None:
            if isinstance(event, CallbackQuery):
                await event.answer()
                await show(event, ROLE_PROMPT_TEXT, role_menu())
            elif isinstance(event, Message):
                await event.answer(ROLE_PROMPT_TEXT, reply_markup=role_menu())
            return None

        if has_user_cookies(user.id):
            return await handler(event, data)

        if isinstance(event, CallbackQuery):
            await event.answer()
            await show(event, AUTH_REQUIRED_TEXT, auth_menu())
        elif isinstance(event, Message):
            await event.answer(AUTH_REQUIRED_TEXT, reply_markup=auth_menu())
        return None
