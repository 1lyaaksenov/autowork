from aiogram import Router

from app.bot.handlers import announce, auth, contacts, lesson_done, notes, report, schedule, start, stubs


def build_router() -> Router:
    router = Router(name="root")
    # порядок важен: auth ловит отмену входа до lesson_done, stubs ловит прочие сообщения последним
    router.include_routers(
        start.router,
        auth.router,
        schedule.router,
        report.router,
        announce.router,
        notes.router,
        contacts.router,
        lesson_done.router,
        stubs.router,
    )
    return router
