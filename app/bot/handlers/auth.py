"""Авторизация пользователя в CRM через бота (логин, пароль, код с почты)."""
import logging
from contextlib import suppress

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import keyboards as kb
from app.bot.callbacks import Menu, Step
from app.bot.helpers import ERROR_TEXT, strip_keyboard
from app.bot.states import Auth
from app.config import get_settings
from app.crm.browser import CrmBrowser
from app.crm.cookie_store import delete_user_cookies, has_user_cookies
from app.services.browser_worker import BrowserWorker
from app.services.lesson_service import LessonService

log = logging.getLogger(__name__)
router = Router(name="auth")


async def _start_login(message: Message, state: FSMContext, user_id: int,
                       worker: BrowserWorker, lessons: LessonService) -> None:
    await state.clear()
    if lessons.is_open(user_id):
        with suppress(Exception):
            await worker.run(lessons.close, user_id)
    await state.set_state(Auth.email)
    await message.answer(
        "Введите логин (email) от личного кабинета CRM:",
        reply_markup=kb.cancel_menu(),
    )


@router.message(Command("login"))
async def login_cmd(message: Message, state: FSMContext, user_id: int,
                    worker: BrowserWorker, lessons: LessonService):
    await _start_login(message, state, user_id, worker, lessons)


@router.callback_query(Menu.filter(F.action == "login"))
async def login_btn(callback: CallbackQuery, state: FSMContext, user_id: int,
                    worker: BrowserWorker, lessons: LessonService):
    await callback.answer()
    await strip_keyboard(callback)
    await _start_login(callback.message, state, user_id, worker, lessons)


@router.message(Auth.email, F.text)
async def got_email(message: Message, state: FSMContext):
    email = message.text.strip()
    if not email:
        await message.answer("Логин не может быть пустым. Введите логин (email):")
        return
    await state.update_data(email=email)
    await state.set_state(Auth.password)
    await message.answer(
        "Введите пароль (сообщение с паролем будет сразу удалено из чата):",
        reply_markup=kb.cancel_menu(),
    )


@router.message(Auth.password, F.text)
async def got_password(message: Message, state: FSMContext, user_id: int, user_role: str | None,
                       worker: BrowserWorker, browser: CrmBrowser):
    password = message.text.strip()
    with suppress(Exception):
        await message.delete()

    data = await state.get_data()
    email = data.get("email", "")
    await state.update_data(email="")  # не держим логин в памяти дольше нужного

    if not password:
        await message.answer("Пароль не может быть пустым. Введите пароль:", reply_markup=kb.cancel_menu())
        return

    status_msg = await message.answer("⏳ Выполняю вход в личный кабинет...")
    try:
        result = await worker.run(browser.begin_login, user_id, email, password)
    except Exception:
        log.exception("Ошибка при входе (user=%d)", user_id)
        await state.clear()
        await status_msg.edit_text(ERROR_TEXT, reply_markup=kb.auth_menu())
        return

    ttl = get_settings().session_ttl_minutes
    if result.status == "ok":
        await state.clear()
        if user_role is None:
            await status_msg.edit_text(
                f"✅ Вход выполнен! Сессия сохранена в зашифрованном виде и остаётся открытой {ttl} мин после последней команды.\n\n"
                "Кто вы? Выберите свою роль:",
                reply_markup=kb.role_menu(),
            )
        else:
            await status_msg.edit_text(
                f"✅ Вход выполнен! Сессия сохранена в зашифрованном виде и остаётся открытой {ttl} мин после последней команды.",
                reply_markup=kb.main_menu(user_role),
            )
    elif result.status == "need_2fa":
        await state.set_state(Auth.code)
        await status_msg.edit_text(
            "📧 Сайт запросил код подтверждения с почты.\nВведите код из письма:",
            reply_markup=kb.cancel_menu(),
        )
    else:
        await state.clear()
        await status_msg.edit_text(
            f"❌ {result.message or 'Не удалось войти.'}",
            reply_markup=kb.auth_menu(),
        )


@router.message(Auth.code, F.text)
async def got_code(message: Message, state: FSMContext, user_id: int, user_role: str | None,
                   worker: BrowserWorker, browser: CrmBrowser):
    code = message.text.strip()
    if not code:
        await message.answer("Введите код из письма:", reply_markup=kb.cancel_menu())
        return

    status_msg = await message.answer("⏳ Проверяю код...")
    try:
        result = await worker.run(browser.finish_2fa, user_id, code)
    except Exception:
        log.exception("Ошибка при проверке 2FA-кода (user=%d)", user_id)
        await state.clear()
        await status_msg.edit_text(ERROR_TEXT, reply_markup=kb.auth_menu())
        return

    ttl = get_settings().session_ttl_minutes
    if result.status == "ok":
        await state.clear()
        if user_role is None:
            await status_msg.edit_text(
                f"✅ Вход выполнен! Куки зашифрованы, вкладка будет открыта {ttl} мин после последней команды.\n\n"
                "Кто вы? Выберите свою роль:",
                reply_markup=kb.role_menu(),
            )
        else:
            await status_msg.edit_text(
                f"✅ Вход выполнен! Куки зашифрованы, вкладка будет открыта {ttl} мин после последней команды.",
                reply_markup=kb.main_menu(user_role),
            )
    elif result.status == "bad_code":
        await status_msg.edit_text(
            f"❌ {result.message}\nВведите код повторно:",
            reply_markup=kb.cancel_menu(),
        )
    else:
        await state.clear()
        await status_msg.edit_text(
            f"❌ {result.message or 'Сессия входа истекла.'}",
            reply_markup=kb.auth_menu(),
        )


@router.callback_query(StateFilter(Auth), Step.filter(F.action == "cancel"))
async def cancel_auth(callback: CallbackQuery, state: FSMContext, user_id: int, user_role: str | None,
                      worker: BrowserWorker, browser: CrmBrowser):
    await callback.answer()
    await strip_keyboard(callback)
    await state.clear()
    with suppress(Exception):
        await worker.run(browser.close_session, user_id)
    if has_user_cookies(user_id):
        keyboard = kb.main_menu(user_role) if user_role else kb.role_menu()
    else:
        keyboard = kb.auth_menu()
    await callback.message.answer("Вход отменён.", reply_markup=keyboard)


async def _do_logout(message: Message, state: FSMContext, user_id: int,
                     worker: BrowserWorker, browser: CrmBrowser, lessons: LessonService) -> None:
    await state.clear()
    lessons.drop(user_id)
    with suppress(Exception):
        await worker.run(browser.close_session, user_id)
    delete_user_cookies(user_id)
    await message.answer(
        "Вы вышли из аккаунта. Сохранённые куки удалены, вкладка закрыта.",
        reply_markup=kb.auth_menu(),
    )


@router.message(Command("logout"))
async def logout_cmd(message: Message, state: FSMContext, user_id: int,
                     worker: BrowserWorker, browser: CrmBrowser, lessons: LessonService):
    await _do_logout(message, state, user_id, worker, browser, lessons)


@router.callback_query(Menu.filter(F.action == "logout"))
async def logout_btn(callback: CallbackQuery, state: FSMContext, user_id: int,
                     worker: BrowserWorker, browser: CrmBrowser, lessons: LessonService):
    await callback.answer()
    await strip_keyboard(callback)
    await _do_logout(callback.message, state, user_id, worker, browser, lessons)
