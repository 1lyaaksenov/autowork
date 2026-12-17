from datetime import date, timedelta

from aiogram import F, Router
from aiogram.types import CallbackQuery

from app.bot.callbacks import Menu, Week
from app.bot.helpers import load, show
from app.bot.keyboards import main_menu, week_menu
from app.crm.browser import CrmBrowser
from app.crm.calendar import format_schedule
from app.services.browser_worker import BrowserWorker
from app.services.lesson_service import LessonService
from app.services.schedule_service import fetch_next_lesson, fetch_week

router = Router(name="schedule")

BUSY_TEXT = "Сейчас идёт проведение урока. Закончите его или нажмите «Отмена»."


@router.callback_query(Menu.filter(F.action == "next_lesson"))
async def next_lesson(callback: CallbackQuery, user_id: int, user_role: str | None, is_admin: bool,
                      worker: BrowserWorker, browser: CrmBrowser, lessons: LessonService):
    if lessons.is_open(user_id):  # вкладка этого пользователя занята формой урока
        await callback.answer(BUSY_TEXT, show_alert=True)
        return
    text = await load(callback, worker, fetch_next_lesson, browser, user_id, user_role, role=user_role)
    if text:
        await show(callback, text, main_menu(user_role, is_admin))


@router.callback_query(Menu.filter(F.action == "week"))
@router.callback_query(Week.filter())
async def week(callback: CallbackQuery, user_id: int, user_role: str | None, worker: BrowserWorker,
               browser: CrmBrowser, lessons: LessonService, callback_data: Menu | Week):
    if lessons.is_open(user_id):
        await callback.answer(BUSY_TEXT, show_alert=True)
        return
    monday = None
    if isinstance(callback_data, Week) and callback_data.monday:
        monday = date.fromisoformat(callback_data.monday)
    result = await load(callback, worker, fetch_week, browser, user_id, monday, True, role=user_role)
    if result:
        monday, schedule = result
        sunday = monday + timedelta(days=6)
        text = f"Неделя {monday:%d.%m} - {sunday:%d.%m}\n\n{format_schedule(schedule, role=user_role)}"
        await show(callback, text, week_menu(monday))
