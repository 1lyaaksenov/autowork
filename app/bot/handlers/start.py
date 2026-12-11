from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot.callbacks import Menu
from app.bot.helpers import AUTH_REQUIRED_TEXT, show
from app.bot.keyboards import auth_menu, main_menu
from app.crm.cookie_store import has_user_cookies
from app.services.browser_worker import BrowserWorker
from app.services.lesson_service import LessonService

router = Router(name="start")


@router.message(CommandStart())
async def start(message: Message, state: FSMContext, user_id: int,
                worker: BrowserWorker, lessons: LessonService):
    await state.clear()
    if lessons.is_open(user_id):  # незаконченный урок пользователя: сбрасываем форму
        await worker.run(lessons.close, user_id)
    if not has_user_cookies(user_id):
        await message.answer(f"Здравствуйте!\n\n{AUTH_REQUIRED_TEXT}", reply_markup=auth_menu())
        return
    await message.answer("Здравствуйте! Выберите действие:", reply_markup=main_menu())


@router.callback_query(Menu.filter(F.action == "menu"))
async def menu(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    await show(callback, "Выберите действие:", main_menu())
