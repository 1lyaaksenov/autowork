"""Точка входа: python main.py"""
import asyncio
import logging
from contextlib import suppress

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

from app.bot.handlers import build_router
from app.bot.middlewares import AuthRequiredMiddleware, UserContextMiddleware
from app.config import get_settings
from app.crm.browser import CrmBrowser
from app.services.announce_service import AnnounceScheduler
from app.services.announce_store import AnnounceStore
from app.services.browser_worker import BrowserWorker
from app.services.lesson_service import LessonService
from app.services.notes_store import NotesStore
from app.services.pyrogram_service import PyrogramService

CLEANUP_INTERVAL_SECONDS = 120  # как часто проверять истёкшие (40 мин) вкладки


async def cleanup_sessions(worker: BrowserWorker, browser: CrmBrowser) -> None:
    while True:
        await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)
        try:
            await worker.run(browser.cleanup_expired)
        except Exception:
            logging.exception("Ошибка при очистке неактивных сессий")


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    settings.require_bot()

    worker = BrowserWorker()
    browser = CrmBrowser()
    lessons = LessonService(browser)
    pyrogram = PyrogramService()
    announce_store = AnnounceStore(settings.scheduler_db)
    announce_scheduler = AnnounceScheduler(
        store=announce_store,
        worker=worker,
        browser=browser,
        lessons=lessons,
    )
    notes_store = NotesStore(settings.notes_db)
    browser.set_on_expire(lessons.drop)

    dispatcher = Dispatcher(
        storage=MemoryStorage(),
        worker=worker,
        browser=browser,
        lessons=lessons,
        pyrogram=pyrogram,
        announce_store=announce_store,
        notes_store=notes_store,
    )
    user_ctx = UserContextMiddleware(settings.admin_id, notes_store=notes_store)
    dispatcher.message.outer_middleware(user_ctx)
    dispatcher.callback_query.outer_middleware(user_ctx)

    auth_required = AuthRequiredMiddleware()
    dispatcher.message.middleware(auth_required)
    dispatcher.callback_query.middleware(auth_required)

    dispatcher.include_router(build_router())

    bot = Bot(settings.bot_token)
    cleanup_task = asyncio.create_task(cleanup_sessions(worker, browser))
    scheduler_task = asyncio.create_task(announce_scheduler.run_forever(bot))
    try:
        await dispatcher.start_polling(bot)
    finally:
        cleanup_task.cancel()
        scheduler_task.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup_task
        with suppress(asyncio.CancelledError):
            await scheduler_task
        await pyrogram.close_all()
        await worker.run(browser.close)
        worker.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
