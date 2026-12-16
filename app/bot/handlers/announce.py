"""Раздел «Анонс»: отправка анонса сейчас, отложенная отправка и управление очередью."""
import logging
from datetime import date, timedelta

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import keyboards as kb
from app.bot.callbacks import AnnouncePick, AnnounceStep, AnnounceTask, AnnounceWeek, Menu, SchedulePreset
from app.bot.helpers import (
    ERROR_TEXT,
    LOGIN_REQUIRED_TEXT,
    SESSION_EXPIRED_TEXT,
    load,
    show,
    strip_keyboard,
)
from app.bot.states import Announce
from app.config import get_settings
from app.crm.auth import LoginRequired
from app.crm.browser import CrmBrowser, SessionExpired
from app.db import AnnouncementRepository, ROLE_ASSISTANT, ScheduledAnnouncement
from app.services.announce_service import (
    execute_payload_sync,
    fetch_announce_week,
    format_lesson_title,
    format_run_at,
    parse_schedule_time,
    resolve_preset,
)
from app.services.browser_worker import BrowserWorker
from app.services.lesson_service import LessonService

log = logging.getLogger(__name__)
router = Router(name="announce")

BUSY_TEXT = "Сейчас идёт проведение урока. Закончите его или нажмите «Отмена»."

TIME_PROMPT = (
    "🕒 Укажите дату и время отправки (по часовому поясу бота) "
    "или выберите быстрый вариант ниже.\n\n"
    "Примеры ввода:\n"
    "• 18:30\n"
    "• завтра 10:00\n"
    "• 19.12 15:00\n"
    "• +30м / +2ч"
)


def _task_details_text(task: ScheduledAnnouncement) -> str:
    kind = "✍️ Урок + анонс" if task.source == "lesson_done" else "📣 Анонс"
    homework = (task.payload.get("homework") or "—").strip()
    topic = (task.payload.get("topic") or "—").strip()
    students = task.payload.get("students") or []
    lines = [
        f"{kind}  #{task.id}",
        f"🕒 Отправка: {format_run_at(task.run_at)}",
        f"📚 Урок: {task.lesson_title}",
        f"Тема: {topic}",
        f"Анонс: {homework[:350]}{'…' if len(homework) > 350 else ''}",
    ]
    if students:
        present = sum(1 for s in students if s.get("present", True))
        absent = len(students) - present
        lines.append(f"Учеников отмечено: {len(students)} (были: {present}, нет: {absent})")
    if not get_settings().allow_save:
        lines.append("\n⚠️ В .env стоит ALLOW_SAVE=0 — форма заполнится без нажатия «Сохранить».")
    return "\n".join(lines)


async def _show_hub(callback: CallbackQuery, state: FSMContext, user_id: int,
                    announce_store: AnnouncementRepository) -> None:
    await state.clear()
    pending = announce_store.count_pending(user_id)
    text = (
        "📣 Отправка анонсов и отложенные задачи\n\n"
        f"Запланировано отправок: {pending}"
    )
    await show(callback, text, kb.announce_hub_menu(pending))


async def _show_scheduled_list(callback: CallbackQuery, state: FSMContext, user_id: int,
                               announce_store: AnnouncementRepository) -> None:
    await state.clear()
    tasks = announce_store.list_pending(user_id)
    if not tasks:
        await show(callback, "Запланированных отправок пока нет.", kb.announce_hub_menu(0))
        return
    await show(
        callback,
        f"📋 Запланированные отправки ({len(tasks)}):\nВыберите задачу для просмотра, переноса или отмены.",
        kb.scheduled_list_menu(tasks),
    )


async def _show_week_picker(callback: CallbackQuery, state: FSMContext, user_id: int,
                            user_role: str | None, worker: BrowserWorker, browser: CrmBrowser,
                            monday: date | None = None) -> None:
    result = await load(callback, worker, fetch_announce_week, browser, user_id, monday, role=user_role)
    if not result:
        return
    shown_monday, lessons = result
    sunday = shown_monday + timedelta(days=6)
    await state.set_state(Announce.choosing)
    await state.update_data(lessons=lessons, monday=shown_monday.isoformat())

    header = f"Выберите урок для анонса\nНеделя {shown_monday:%d.%m} – {sunday:%d.%m}"
    if not lessons:
        header += "\n\nНа этой неделе занятий не найдено. Переключите неделю кнопками ниже."
    await show(callback, header, kb.announce_lessons_menu(shown_monday, lessons))


async def _show_delivery_choice(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    lesson = data["lesson"]
    title = format_lesson_title(lesson)
    homework = data.get("homework") or "—"
    topic = data.get("topic") or "—"
    allow_save = get_settings().allow_save

    lines = [
        f"📣 Анонс для урока: {title}",
        f"Тема: {topic}",
        f"Анонс: {homework[:350]}{'…' if len(homework) > 350 else ''}",
        "",
        "Отправить сейчас или запланировать на определённое время?",
    ]
    if not allow_save:
        lines.append("⚠️ Сейчас стоит ALLOW_SAVE=0: форма заполнится без нажатия «Сохранить».")

    await state.set_state(Announce.delivery)
    await message.answer("\n".join(lines), reply_markup=kb.announce_delivery_step())


async def _save_scheduled(message: Message, state: FSMContext, user_id: int,
                          announce_store: AnnouncementRepository, run_at) -> None:
    data = await state.get_data()
    lesson = data["lesson"]
    title = format_lesson_title(lesson)
    payload = {
        "homework": data.get("homework", ""),
        "topic": data.get("topic", ""),
        "students": [],
    }
    task = announce_store.create(
        user_id=user_id,
        source="announce",
        run_at=run_at,
        lesson=lesson,
        lesson_title=title,
        payload=payload,
    )
    await state.clear()
    note = "" if get_settings().allow_save else "\n⚠️ В .env стоит ALLOW_SAVE=0 (тестовый режим без сохранения)."
    await message.answer(
        f"✅ Отправка анонса запланирована (#{task.id})!\n"
        f"🕒 Когда: {format_run_at(task.run_at)}\n"
        f"📚 Урок: {task.lesson_title}{note}",
        reply_markup=kb.after_schedule_menu(),
    )


async def _apply_reschedule(message: Message, state: FSMContext, user_id: int,
                            user_role: str | None, announce_store: AnnouncementRepository,
                            new_run_at) -> None:
    data = await state.get_data()
    task_id = data.get("reschedule_task_id")
    updated = announce_store.reschedule(task_id, user_id, new_run_at) if task_id else None
    await state.clear()
    if updated is None:
        await message.answer("Задача уже выполнена или отменена.", reply_markup=kb.main_menu(user_role))
        return
    await message.answer(
        f"✅ Время отправки перенесено!\n\n{_task_details_text(updated)}",
        reply_markup=kb.scheduled_task_menu(updated.id),
    )


# --- вход в раздел и навигация ----------------------------------------------
@router.callback_query(Menu.filter(F.action == "announce"))
async def open_announce_hub(callback: CallbackQuery, state: FSMContext, user_id: int,
                            user_role: str | None, announce_store: AnnouncementRepository):
    if user_role == ROLE_ASSISTANT:
        await callback.answer("Эта функция доступна только тьюторам", show_alert=True)
        return
    await callback.answer()
    await _show_hub(callback, state, user_id, announce_store)


@router.callback_query(AnnounceStep.filter(F.action == "new"))
async def start_new_announce(callback: CallbackQuery, state: FSMContext, user_id: int,
                             user_role: str | None, worker: BrowserWorker, browser: CrmBrowser,
                             lessons: LessonService):
    if lessons.is_open(user_id):
        await callback.answer(BUSY_TEXT, show_alert=True)
        return
    await state.clear()
    await _show_week_picker(callback, state, user_id, user_role, worker, browser, monday=None)


@router.callback_query(Announce.choosing, AnnounceWeek.filter())
async def switch_announce_week(callback: CallbackQuery, callback_data: AnnounceWeek,
                               state: FSMContext, user_id: int, user_role: str | None,
                               worker: BrowserWorker, browser: CrmBrowser, lessons: LessonService):
    if lessons.is_open(user_id):
        await callback.answer(BUSY_TEXT, show_alert=True)
        return
    monday = date.fromisoformat(callback_data.monday) if callback_data.monday else None
    await _show_week_picker(callback, state, user_id, user_role, worker, browser, monday=monday)


@router.callback_query(Announce.choosing, AnnouncePick.filter())
async def pick_announce_lesson(callback: CallbackQuery, callback_data: AnnouncePick, state: FSMContext):
    data = await state.get_data()
    lessons = data.get("lessons") or []
    if callback_data.index >= len(lessons):
        await callback.answer("Список уроков устарел, выберите заново.", show_alert=True)
        return
    lesson = lessons[callback_data.index]
    await callback.answer()
    await strip_keyboard(callback)
    await state.update_data(lesson=lesson, homework="", topic="")
    await state.set_state(Announce.homework)
    await callback.message.answer(
        f"📚 Выбран урок: {format_lesson_title(lesson)}\n\n"
        "Отправьте текст анонса (домашнего задания) целиком — с эмодзи и переносами строк:",
        reply_markup=kb.announce_cancel_menu(),
    )


# --- ввод текста анонса и темы ----------------------------------------------
@router.message(Announce.homework, F.text)
async def got_announce_homework(message: Message, state: FSMContext):
    text = message.text.strip()
    if not text:
        await message.answer("Текст анонса не может быть пустым. Отправьте текст:")
        return
    await state.update_data(homework=text)
    await state.set_state(Announce.topic)
    await message.answer(
        "Введите тему занятия (или нажмите «Пропустить», чтобы не менять поле темы):",
        reply_markup=kb.announce_topic_step(),
    )


@router.message(Announce.topic, F.text)
async def got_announce_topic(message: Message, state: FSMContext):
    await state.update_data(topic=message.text.strip())
    await _show_delivery_choice(message, state)


@router.callback_query(Announce.topic, AnnounceStep.filter(F.action == "skip_topic"))
async def skip_announce_topic(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await strip_keyboard(callback)
    await state.update_data(topic="")
    await _show_delivery_choice(callback.message, state)


# --- выбор: сейчас или отложить ---------------------------------------------
@router.callback_query(Announce.delivery, AnnounceStep.filter(F.action == "send_now"))
async def send_announce_now(callback: CallbackQuery, state: FSMContext, user_id: int,
                            user_role: str | None, worker: BrowserWorker, browser: CrmBrowser,
                            lessons: LessonService):
    if lessons.is_open(user_id):
        await callback.answer(BUSY_TEXT, show_alert=True)
        return
    data = await state.get_data()
    lesson = data["lesson"]
    payload = {
        "homework": data.get("homework", ""),
        "topic": data.get("topic", ""),
        "students": [],
    }
    await callback.answer()
    await strip_keyboard(callback)
    status_msg = await callback.message.answer("⏳ Открываю форму урока в CRM и заполняю анонс...")

    try:
        result = await worker.run(execute_payload_sync, browser, user_id, lesson, payload, False)
    except LoginRequired:
        await state.clear()
        await status_msg.edit_text(LOGIN_REQUIRED_TEXT, reply_markup=kb.auth_menu())
        return
    except SessionExpired:
        await state.clear()
        await status_msg.edit_text(SESSION_EXPIRED_TEXT, reply_markup=kb.main_menu(user_role))
        return
    except Exception as exc:
        log.exception("Ошибка немедленной отправки анонса (user=%d)", user_id)
        await state.clear()
        await status_msg.edit_text(f"{ERROR_TEXT}\n\n{exc}", reply_markup=kb.main_menu(user_role))
        return

    await state.clear()
    title = format_lesson_title(lesson)
    if result["saved"]:
        await status_msg.edit_text(
            f"✅ Анонс отправлен и сохранён в CRM!\nУрок: {title}",
            reply_markup=kb.main_menu(user_role),
        )
    else:
        await status_msg.edit_text(
            f"🧪 Форма для «{title}» заполнена, но не сохранена (в .env стоит ALLOW_SAVE=0).",
            reply_markup=kb.main_menu(user_role),
        )


@router.callback_query(Announce.delivery, AnnounceStep.filter(F.action == "schedule"))
async def ask_announce_time(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await strip_keyboard(callback)
    await state.set_state(Announce.schedule_time)
    await callback.message.answer(TIME_PROMPT, reply_markup=kb.schedule_time_menu(cancel_for_announce=True))


@router.callback_query(Announce.schedule_time, SchedulePreset.filter())
async def picked_announce_preset(callback: CallbackQuery, callback_data: SchedulePreset,
                                 state: FSMContext, user_id: int,
                                 announce_store: AnnouncementRepository):
    await callback.answer()
    await strip_keyboard(callback)
    run_at = resolve_preset(callback_data.preset)
    await _save_scheduled(callback.message, state, user_id, announce_store, run_at)


@router.message(Announce.schedule_time, F.text)
async def entered_announce_time(message: Message, state: FSMContext, user_id: int,
                                announce_store: AnnouncementRepository):
    try:
        run_at = parse_schedule_time(message.text)
    except ValueError as err:
        await message.answer(
            f"❌ {err}\n\n{TIME_PROMPT}",
            reply_markup=kb.schedule_time_menu(cancel_for_announce=True),
        )
        return
    await _save_scheduled(message, state, user_id, announce_store, run_at)


# --- список запланированных, перенос и отмена -------------------------------
@router.callback_query(AnnounceStep.filter(F.action.in_({"list", "back_list"})))
async def open_scheduled_list(callback: CallbackQuery, state: FSMContext, user_id: int,
                              announce_store: AnnouncementRepository):
    await callback.answer()
    await _show_scheduled_list(callback, state, user_id, announce_store)


@router.callback_query(AnnounceTask.filter(F.action == "view"))
async def view_scheduled_task(callback: CallbackQuery, callback_data: AnnounceTask,
                              user_id: int, announce_store: AnnouncementRepository):
    task = announce_store.get(callback_data.task_id, user_id=user_id)
    if task is None or task.status != "pending":
        await callback.answer("Эта задача уже выполнена или отменена.", show_alert=True)
        return
    await callback.answer()
    await show(callback, _task_details_text(task), kb.scheduled_task_menu(task.id))


@router.callback_query(AnnounceTask.filter(F.action == "cancel"))
async def cancel_scheduled_task(callback: CallbackQuery, callback_data: AnnounceTask,
                                state: FSMContext, user_id: int,
                                announce_store: AnnouncementRepository):
    removed = announce_store.cancel(callback_data.task_id, user_id=user_id)
    await callback.answer("Отправка отменена" if removed else "Задача уже неактивна")
    await _show_scheduled_list(callback, state, user_id, announce_store)


@router.callback_query(AnnounceTask.filter(F.action == "reschedule"))
async def start_reschedule_task(callback: CallbackQuery, callback_data: AnnounceTask,
                                state: FSMContext, user_id: int,
                                announce_store: AnnouncementRepository):
    task = announce_store.get(callback_data.task_id, user_id=user_id)
    if task is None or task.status != "pending":
        await callback.answer("Эта задача уже выполнена или отменена.", show_alert=True)
        return
    await callback.answer()
    await strip_keyboard(callback)
    await state.set_state(Announce.reschedule_time)
    await state.update_data(reschedule_task_id=task.id)
    await callback.message.answer(
        f"Перенос задачи #{task.id} ({task.lesson_title})\n"
        f"Текущее время: {format_run_at(task.run_at)}\n\n{TIME_PROMPT}",
        reply_markup=kb.schedule_time_menu(cancel_for_announce=True),
    )


@router.callback_query(Announce.reschedule_time, SchedulePreset.filter())
async def picked_reschedule_preset(callback: CallbackQuery, callback_data: SchedulePreset,
                                   state: FSMContext, user_id: int, user_role: str | None,
                                   announce_store: AnnouncementRepository):
    await callback.answer()
    await strip_keyboard(callback)
    new_run_at = resolve_preset(callback_data.preset)
    await _apply_reschedule(callback.message, state, user_id, user_role, announce_store, new_run_at)


@router.message(Announce.reschedule_time, F.text)
async def entered_reschedule_time(message: Message, state: FSMContext, user_id: int,
                                  user_role: str | None, announce_store: AnnouncementRepository):
    try:
        new_run_at = parse_schedule_time(message.text)
    except ValueError as err:
        await message.answer(
            f"❌ {err}\n\n{TIME_PROMPT}",
            reply_markup=kb.schedule_time_menu(cancel_for_announce=True),
        )
        return
    await _apply_reschedule(message, state, user_id, user_role, announce_store, new_run_at)


# --- отмена диалога ---------------------------------------------------------
@router.callback_query(AnnounceStep.filter(F.action == "cancel"))
async def cancel_announce_flow(callback: CallbackQuery, state: FSMContext, user_role: str | None):
    await callback.answer()
    await strip_keyboard(callback)
    await state.clear()
    await callback.message.answer("Действие отменено.", reply_markup=kb.main_menu(user_role))


@router.callback_query(AnnounceStep.filter())
@router.callback_query(AnnouncePick.filter())
@router.callback_query(AnnounceWeek.filter())
async def stale_announce_button(callback: CallbackQuery):
    await callback.answer("Эта кнопка уже неактуальна", show_alert=True)
