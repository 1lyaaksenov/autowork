"""Мидлвари доступа: синхронизация пользователя в БД, выбор роли и проверка авторизации в CRM."""
from aiogram import BaseMiddleware
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot.callbacks import Menu
from app.bot.helpers import AUTH_REQUIRED_TEXT, ROLE_PROMPT_TEXT, show
from app.bot.keyboards import auth_menu, role_menu
from app.crm.cookie_store import has_user_cookies
from app.db.users import UserRepository


class UserContextMiddleware(BaseMiddleware):
    """Синхронизирует пользователя в таблице users и прокидывает контекст в обработчики."""

    def __init__(self, admin_id: int | None, users_repo: UserRepository) -> None:
        self.admin_id = admin_id
        self.users_repo = users_repo

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        if user is None:
            return None
        is_admin = self.admin_id is not None and user.id == self.admin_id
        record = self.users_repo.upsert_from_tg(
            user_id=user.id,
            username=user.username,
            full_name=user.full_name,
            is_admin=is_admin,
        )
        data["user_id"] = user.id
        data["is_admin"] = is_admin
        data["user_role"] = record.role
        data["user_record"] = record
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
