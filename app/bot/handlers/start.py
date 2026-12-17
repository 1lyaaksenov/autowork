from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot.callbacks import Menu, Role
from app.bot.helpers import AUTH_REQUIRED_TEXT, ROLE_PROMPT_TEXT, show
from app.bot.keyboards import auth_menu, main_menu, role_menu
from app.crm.cookie_store import has_user_cookies
from app.services.browser_worker import BrowserWorker
from app.services.lesson_service import LessonService
from app.db import ROLE_LABELS, VALID_ROLES, UserRepository

router = Router(name="start")

BUSY_TEXT = "Сейчас идёт проведение урока. Закончите его или нажмите «Отмена»."


@router.message(CommandStart())
async def start(message: Message, state: FSMContext, user_id: int, user_role: str | None,
                is_admin: bool, worker: BrowserWorker, lessons: LessonService):
    await state.clear()
    if lessons.is_open(user_id):  # незаконченный урок пользователя: сбрасываем форму
        await worker.run(lessons.close, user_id)
    if user_role is None:
        await message.answer(f"Здравствуйте!\n\n{ROLE_PROMPT_TEXT}", reply_markup=role_menu())
        return
    if not has_user_cookies(user_id):
        await message.answer(f"Здравствуйте!\n\n{AUTH_REQUIRED_TEXT}", reply_markup=auth_menu())
        return
    await message.answer("Здравствуйте! Выберите действие:", reply_markup=main_menu(user_role, is_admin))


@router.message(Command("role"))
async def role_cmd(message: Message, state: FSMContext, user_id: int, lessons: LessonService):
    if lessons.is_open(user_id):
        await message.answer(BUSY_TEXT)
        return
    await state.clear()
    await message.answer(ROLE_PROMPT_TEXT, reply_markup=role_menu())


@router.callback_query(Menu.filter(F.action == "role"))
async def role_btn(callback: CallbackQuery, state: FSMContext, user_id: int, lessons: LessonService):
    if lessons.is_open(user_id):
        await callback.answer(BUSY_TEXT, show_alert=True)
        return
    await callback.answer()
    await state.clear()
    await show(callback, ROLE_PROMPT_TEXT, role_menu())


@router.callback_query(Role.filter(F.value.in_(VALID_ROLES)))
async def pick_role(callback: CallbackQuery, callback_data: Role, state: FSMContext,
                    user_id: int, is_admin: bool, users_repo: UserRepository):
    await callback.answer()
    await state.clear()
    role = callback_data.value
    users_repo.set_role(user_id, role)
    label = ROLE_LABELS[role]

    if not has_user_cookies(user_id):
        await show(callback, f"Роль выбрана: {label}.\n\n{AUTH_REQUIRED_TEXT}", auth_menu())
        return
    await show(callback, f"Роль выбрана: {label}.\nВыберите действие:", main_menu(role, is_admin))


@router.callback_query(Menu.filter(F.action == "menu"))
async def menu(callback: CallbackQuery, state: FSMContext, user_role: str | None, is_admin: bool):
    await callback.answer()
    await state.clear()
    if user_role is None:
        await show(callback, ROLE_PROMPT_TEXT, role_menu())
        return
    await show(callback, "Выберите действие:", main_menu(user_role, is_admin))
