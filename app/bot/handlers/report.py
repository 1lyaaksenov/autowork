"""Генерация отчёта за прошлую неделю, проверка и отправка через Pyrogram."""
import logging
from contextlib import suppress
from datetime import timedelta

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import keyboards as kb
from app.bot.callbacks import Menu, ReportStep
from app.bot.helpers import (
    ERROR_TEXT,
    LOGIN_REQUIRED_TEXT,
    SESSION_EXPIRED_TEXT,
    show,
    strip_keyboard,
)
from app.bot.states import Report
from app.bot.texts import format_report
from app.crm.auth import LoginRequired
from app.crm.browser import CrmBrowser, SessionExpired
from app.services.browser_worker import BrowserWorker
from app.services.lesson_service import LessonService
from app.services.pyrogram_service import (
    PyrogramAuthError,
    PyrogramAuthRequired,
    PyrogramNotConfigured,
    PyrogramService,
)
from app.services.report_service import fetch_previous_week_report_items

log = logging.getLogger(__name__)
router = Router(name="report")

BUSY_TEXT = "Сейчас идёт проведение урока. Закончите его или нажмите «Отмена»."


async def _ask_good_news(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    items = data["items"]
    idx = data["i"]
    if idx >= len(items):
        await _show_preview(message, state)
        return
    item = items[idx]
    await state.set_state(Report.good_news)
    await message.answer(
        f"📋 Урок {idx + 1}/{len(items)}\n"
        f"Педагог: {item['teacher']}\n"
        f"Локация: {item['location']}\n"
        f"Группа: {item['group']}\n"
        f"Модуль: {item['module']}\n"
        f"Дети: {item['attendance']}\n\n"
        "Введите «Хорошие новости /победы»:",
        reply_markup=kb.report_news_step(),
    )


async def _ask_comment(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    item = data["items"][data["i"]]
    await state.set_state(Report.comment)
    await message.answer(
        f"💬 Введите «Комментарии» для {item['group']} ({item['module']}):",
        reply_markup=kb.report_comment_step(),
    )


async def _save_entry_and_next(message: Message, state: FSMContext, comment: str) -> None:
    data = await state.get_data()
    item = dict(data["items"][data["i"]])
    item["good_news"] = data.get("current_news", "-")
    item["comment"] = comment or "-"
    entries = [*data["entries"], item]
    await state.update_data(entries=entries, i=data["i"] + 1, current_news="-")
    await _ask_good_news(message, state)


async def _show_preview(message: Message, state: FSMContext, report_text: str | None = None) -> None:
    data = await state.get_data()
    if report_text is None:
        entries = data.get("entries") or []
        if not entries:
            await state.clear()
            await message.answer("Ни один урок не добавлен в отчёт.", reply_markup=kb.main_menu())
            return
        report_text = format_report(entries)

    await state.update_data(report_text=report_text)
    await state.set_state(Report.confirm)

    # Показываем сам отчёт (если длинный — частями по 4000 символов)
    for start in range(0, len(report_text), 4000):
        await message.answer(report_text[start:start + 4000])

    await message.answer(
        "Норм ли отчёт? Отправляем через Pyrogram?\n\n"
        "Если нужно что-то поправить — скопируйте отчёт выше, отредактируйте "
        "и просто отправьте сюда новым сообщением (или нажмите «📝 Отредактировать текст»).",
        reply_markup=kb.report_confirm_step(),
    )


async def _try_send(message: Message, state: FSMContext, user_id: int,
                    pyrogram: PyrogramService) -> None:
    data = await state.get_data()
    report_text = data.get("report_text", "")
    if not report_text:
        await state.clear()
        await message.answer("Текст отчёта пуст.", reply_markup=kb.main_menu())
        return

    status_msg = await message.answer("⏳ Отправляю отчёт через Pyrogram...")
    try:
        await pyrogram.send_report(user_id, report_text)
    except PyrogramNotConfigured:
        await state.clear()
        await status_msg.edit_text(
            "Pyrogram не настроен: заполните PYROGRAM_API_ID, PYROGRAM_API_HASH и REPORT_CHAT_ID в .env.",
            reply_markup=kb.main_menu(),
        )
    except PyrogramAuthRequired:
        await state.set_state(Report.tg_phone)
        await status_msg.edit_text(
            "Нужна авторизация в Telegram (Pyrogram) для отправки от вашего аккаунта.\n"
            "Введите номер телефона в международном формате (например +79991234567):",
            reply_markup=kb.report_cancel_menu(),
        )
    except Exception:
        log.exception("Не удалось отправить отчёт через Pyrogram (user=%d)", user_id)
        await status_msg.edit_text(
            "Не удалось отправить отчёт через Pyrogram, подробности в консоли.",
            reply_markup=kb.report_confirm_step(),
        )
    else:
        await state.clear()
        await status_msg.edit_text("✅ Отчёт отправлен!", reply_markup=kb.main_menu())


# --- запуск сбора за прошлую неделю -----------------------------------------
@router.callback_query(Menu.filter(F.action == "report"))
async def start_report(callback: CallbackQuery, state: FSMContext, user_id: int,
                       worker: BrowserWorker, browser: CrmBrowser, lessons: LessonService):
    if lessons.is_open(user_id):
        await callback.answer(BUSY_TEXT, show_alert=True)
        return
    await callback.answer()
    await state.clear()
    await show(callback, "⏳ Собираю уроки за прошлую неделю (без отработок)...", None)
    try:
        prev_monday, items = await worker.run(fetch_previous_week_report_items, browser, user_id)
    except LoginRequired:
        await show(callback, LOGIN_REQUIRED_TEXT, kb.auth_menu())
        return
    except SessionExpired:
        await show(callback, SESSION_EXPIRED_TEXT, kb.main_menu())
        return
    except Exception:
        log.exception("Не удалось собрать уроки для отчёта (user=%d)", user_id)
        await show(callback, ERROR_TEXT, kb.main_menu())
        return

    prev_sunday = prev_monday + timedelta(days=6)
    if not items:
        await show(
            callback,
            f"За прошлую неделю ({prev_monday:%d.%m} – {prev_sunday:%d.%m}) обычных уроков не найдено.",
            kb.main_menu(),
        )
        return

    await state.update_data(items=items, entries=[], i=0, current_news="-", report_text="")
    await show(
        callback,
        f"Найдено уроков за {prev_monday:%d.%m} – {prev_sunday:%d.%m}: {len(items)}.\n"
        "Заполним хорошие новости и комментарии по каждому уроку.",
        None,
    )
    await _ask_good_news(callback.message, state)


# --- заполнение хороших новостей и комментариев -----------------------------
@router.message(Report.good_news, F.text)
async def got_good_news(message: Message, state: FSMContext):
    await state.update_data(current_news=message.text.strip() or "-")
    await _ask_comment(message, state)


@router.callback_query(Report.good_news, ReportStep.filter(F.action == "skip"))
async def skip_good_news(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await strip_keyboard(callback)
    await state.update_data(current_news="-")
    await _ask_comment(callback.message, state)


@router.callback_query(Report.good_news, ReportStep.filter(F.action == "skip_lesson"))
async def skip_lesson(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await strip_keyboard(callback)
    data = await state.get_data()
    await state.update_data(i=data["i"] + 1, current_news="-")
    await _ask_good_news(callback.message, state)


@router.message(Report.comment, F.text)
async def got_comment(message: Message, state: FSMContext):
    await _save_entry_and_next(message, state, message.text.strip())


@router.callback_query(Report.comment, ReportStep.filter(F.action == "skip"))
async def skip_comment(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await strip_keyboard(callback)
    await _save_entry_and_next(callback.message, state, "-")


# --- подтверждение, ручное редактирование и отправка ------------------------
@router.callback_query(Report.confirm, ReportStep.filter(F.action == "send"))
async def confirm_send(callback: CallbackQuery, state: FSMContext, user_id: int,
                       pyrogram: PyrogramService):
    await callback.answer()
    await strip_keyboard(callback)
    await _try_send(callback.message, state, user_id, pyrogram)


@router.callback_query(Report.confirm, ReportStep.filter(F.action == "edit_text"))
async def start_edit_text(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await strip_keyboard(callback)
    await state.set_state(Report.edit_text)
    await callback.message.answer(
        "Скопируйте отчёт выше, отредактируйте его и отправьте полностью новым сообщением:",
        reply_markup=kb.report_edit_step(),
    )


@router.callback_query(Report.edit_text, ReportStep.filter(F.action == "back_confirm"))
async def back_to_confirm(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await strip_keyboard(callback)
    data = await state.get_data()
    await _show_preview(callback.message, state, report_text=data.get("report_text") or None)


@router.message(Report.edit_text, F.text)
@router.message(Report.confirm, F.text)
async def got_edited_report(message: Message, state: FSMContext):
    new_text = message.text.strip()
    if not new_text:
        await message.answer("Отчёт не может быть пустым. Пришлите текст отчёта:")
        return
    await _show_preview(message, state, report_text=new_text)


@router.callback_query(Report.confirm, ReportStep.filter(F.action == "restart"))
async def restart_report(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await strip_keyboard(callback)
    await state.update_data(entries=[], i=0, current_news="-", report_text="")
    await _ask_good_news(callback.message, state)


# --- авторизация Pyrogram при первой отправке -------------------------------
@router.message(Report.tg_phone, F.text)
async def got_tg_phone(message: Message, state: FSMContext, user_id: int,
                       pyrogram: PyrogramService):
    phone = message.text.strip()
    with suppress(Exception):
        await message.delete()
    try:
        await pyrogram.start_login(user_id, phone)
    except PyrogramAuthError as err:
        await message.answer(f"❌ {err}", reply_markup=kb.report_cancel_menu())
        return
    except Exception:
        log.exception("Ошибка отправки кода Pyrogram (user=%d)", user_id)
        await state.set_state(Report.confirm)
        await message.answer(
            "Не удалось запросить код Telegram, подробности в консоли.",
            reply_markup=kb.report_confirm_step(),
        )
        return

    await state.set_state(Report.tg_code)
    await message.answer(
        "Код подтверждения отправлен в Telegram.\n"
        "Введите его ЧЕРЕЗ ПРОБЕЛ ИЛИ ДЕФИС (например: 12-345), иначе Telegram аннулирует код:",
        reply_markup=kb.report_cancel_menu(),
    )


@router.message(Report.tg_code, F.text)
async def got_tg_code(message: Message, state: FSMContext, user_id: int,
                      pyrogram: PyrogramService):
    code = message.text.strip()
    with suppress(Exception):
        await message.delete()
    try:
        status = await pyrogram.verify_code(user_id, code)
    except PyrogramAuthError as err:
        await message.answer(f"❌ {err}", reply_markup=kb.report_cancel_menu())
        return
    except Exception:
        log.exception("Ошибка проверки кода Pyrogram (user=%d)", user_id)
        await pyrogram.cancel_login(user_id)
        await state.set_state(Report.confirm)
        await message.answer(
            "Ошибка авторизации Pyrogram, подробности в консоли.",
            reply_markup=kb.report_confirm_step(),
        )
        return

    if status == "need_password":
        await state.set_state(Report.tg_password)
        await message.answer(
            "Введите облачный пароль (2FA) от вашего Telegram (сообщение будет сразу удалено):",
            reply_markup=kb.report_cancel_menu(),
        )
        return

    await _try_send(message, state, user_id, pyrogram)


@router.message(Report.tg_password, F.text)
async def got_tg_password(message: Message, state: FSMContext, user_id: int,
                          pyrogram: PyrogramService):
    password = message.text.strip()
    with suppress(Exception):
        await message.delete()
    try:
        await pyrogram.verify_password(user_id, password)
    except PyrogramAuthError as err:
        await message.answer(f"❌ {err}", reply_markup=kb.report_cancel_menu())
        return
    except Exception:
        log.exception("Ошибка проверки 2FA Pyrogram (user=%d)", user_id)
        await pyrogram.cancel_login(user_id)
        await state.set_state(Report.confirm)
        await message.answer(
            "Ошибка авторизации Pyrogram, подробности в консоли.",
            reply_markup=kb.report_confirm_step(),
        )
        return

    await _try_send(message, state, user_id, pyrogram)


# --- отмена -----------------------------------------------------------------
@router.callback_query(ReportStep.filter(F.action == "cancel"))
async def cancel_report(callback: CallbackQuery, state: FSMContext, user_id: int,
                        pyrogram: PyrogramService):
    await callback.answer()
    await strip_keyboard(callback)
    await state.clear()
    await pyrogram.cancel_login(user_id)
    await callback.message.answer("Генерация отчёта отменена.", reply_markup=kb.main_menu())


@router.callback_query(ReportStep.filter())
async def stale_report_button(callback: CallbackQuery):
    await callback.answer("Эта кнопка уже неактуальна", show_alert=True)
