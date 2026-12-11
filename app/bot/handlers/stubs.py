"""Функции, которые ещё не написаны, и запасной обработчик текста."""
from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from app.bot.callbacks import Menu
from app.bot.keyboards import main_menu

router = Router(name="stubs")


@router.callback_query(Menu.filter(F.action == "announce"))
async def in_development(callback: CallbackQuery):
    await callback.answer("Эта функция пока в разработке", show_alert=True)


@router.message()
async def fallback_message(message: Message):
    await message.answer("Выберите действие в меню:", reply_markup=main_menu())
