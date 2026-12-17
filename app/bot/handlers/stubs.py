"""Функции, которые ещё не написаны, и запасной обработчик текста."""
from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from app.bot.callbacks import Menu
from app.bot.keyboards import main_menu

router = Router(name="stubs")


@router.callback_query(Menu.filter(F.action == "announce"))
async def in_development(callback: CallbackQuery, user_role: str | None):
    if user_role == "assistant":
        await callback.answer("Эта функция доступна только тьюторам", show_alert=True)
        return
    await callback.answer("Эта функция пока в разработке", show_alert=True)


@router.message()
async def fallback_message(message: Message, user_role: str | None, is_admin: bool):
    await message.answer("Выберите действие в меню:", reply_markup=main_menu(user_role, is_admin))
