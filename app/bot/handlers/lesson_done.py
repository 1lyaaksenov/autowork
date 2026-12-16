"""Диалог «Провести урок»: бот задаёт вопросы, браузер заполняет форму.

Форма остаётся открытой в изолированной вкладке пользователя. Сохранить её можно
самому в браузере или кнопкой в боте (только при ALLOW_SAVE=1).
"""
import logging
import re
from contextlib import suppress

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot.callbacks import Menu, Pick, SchedulePreset, Step
from app.services.announce_service import (
    format_lesson_title,
    format_run_at,
    parse_schedule_time,
    resolve_preset,
)
from app.bot import keyboards as kb
from app.bot.callbacks import Menu, Pick, Step
from app.bot.helpers import (
    ERROR_TEXT,
    LOGIN_REQUIRED_TEXT,
    SESSION_EXPIRED_TEXT,
    show,
    strip_keyboard,
)
from app.bot.states import LessonDone
from app.bot.texts import form_summary
from app.config import get_settings
from app.crm.auth import LoginRequired
from app.crm.browser import SessionExpired
from app.db import AnnouncementRepository
from app.services.browser_worker import BrowserWorker
from app.services.lesson_service import LessonService


log = logging.getLogger(__name__)
router = Router(name="lesson_done")

BONUS_RE = re.compile(r"\d+(\.\d+)?")


# --- общие функции ----------------------------------------------------------
async def abort(message: Message, state: FSMContext, user_id: int, worker, lessons,
                text: str, keyboard=None, role: str | None = None) -> None:
    """Закрывает форму урока, сбрасывает диалог и возвращает в меню."""
    if role is None:
        role = (await state.get_data()).get("role")
    await state.clear()
    with suppress(Exception):
        await worker.run(lessons.close, user_id)
    await message.answer(text, reply_markup=keyboard or kb.main_menu(role))


async def call(message: Message, state: FSMContext, user_id: int, worker, lessons, func, *args):
    """Выполняет действие в браузере. Возвращает (успех, результат)."""
    try:
        return True, await worker.run(func, user_id, *args)
    except LoginRequired:
        await abort(message, state, user_id, worker, lessons, LOGIN_REQUIRED_TEXT, kb.auth_menu())
        return False, None
    except SessionExpired:
        text = SESSION_EXPIRED_TEXT
    except Exception:
        log.exception("Ошибка при заполнении формы (user=%d)", user_id)
        text = ERROR_TEXT + ". Форма закрыта, начните заново."
    await abort(message, state, user_id, worker, lessons, text)
    return False, None


async def current_student(state: FSMContext) -> dict:
    data = await state.get_data()
    return data["students"][data["i"]]


async def add_log(state: FSMContext, line: str) -> None:
    data = await state.get_data()
    await state.update_data(log=[*data["log"], line])

# Добавить хелпер рядом с add_log:
async def save_student_action(state: FSMContext, action: dict) -> None:
    data = await state.get_data()
    actions = [a for a in data.get("student_actions", []) if str(a["id"]) != str(action["id"])]
    actions.append(action)
    await state.update_data(student_actions=actions)


async def update_student_note_action(state: FSMContext, student_id: str, note: str) -> None:
    data = await state.get_data()
    actions = [dict(a) for a in data.get("student_actions", [])]
    for a in actions:
        if str(a["id"]) == str(student_id):
            a["note"] = note
            break
    await state.update_data(student_actions=actions)


async def ask_student(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    if data["i"] >= len(data["students"]):
        await show_review(message, state)
        return
    student = await current_student(state)
    await state.set_state(LessonDone.bonus)
    await message.answer(
        f"👤 {student['name']} ({data['i'] + 1}/{len(data['students'])})\n"
        f"Списание: {student['writeoff']}\n\n"
        "Введите бонус числом или выберите действие.",
        reply_markup=kb.bonus_step(),
    )


async def next_student(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    await state.update_data(i=data["i"] + 1)
    await ask_student(message, state)


async def ask_note(message: Message, state: FSMContext) -> None:
    student = await current_student(state)
    await state.set_state(LessonDone.note)
    await message.answer(f"Примечание для {student['name']}:", reply_markup=kb.skip_step())


async def ask_topic(message: Message, state: FSMContext) -> None:
    await state.set_state(LessonDone.topic)
    await message.answer("Тема занятия:", reply_markup=kb.skip_step())


async def ask_homework(message: Message, state: FSMContext) -> None:
    await state.set_state(LessonDone.homework)
    await message.answer(
        "Анонс (домашнее задание). Можно отправить текст целиком, "
        "с эмодзи и переносами строк:",
        reply_markup=kb.skip_step(),
    )


async def show_review(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    allow_save = get_settings().allow_save
    lines = [
        "✅ Форма заполнена в браузере.",
        "",
        *data["log"],
        "",
        f"Тема: {data.get('topic') or '—'}",
        f"Анонс: {(data.get('homework') or '—')[:200]}",
        "Комментарий не менялся.",
        "",
    ]
    lines.append(
        "Проверьте форму и сохраните её здесь или в браузере."
        if allow_save
        else "Сохранение через бота отключено (ALLOW_SAVE=0): проверьте форму "
             "в браузере и нажмите «Сохранить» там сами."
    )
    await state.set_state(LessonDone.review)
    await message.answer("\n".join(lines), reply_markup=kb.review_step(allow_save))


# --- запуск и выбор занятия ---------------------------------------------------
@router.callback_query(Menu.filter(F.action == "done"))
async def begin(callback: CallbackQuery, state: FSMContext, user_id: int, user_role: str | None,
                worker: BrowserWorker, lessons: LessonService):
    await callback.answer()
    await state.clear()
    await state.update_data(role=user_role)
    await show(callback, "⏳ Открываю календарь...", None)
    ok, found = await call(callback.message, state, user_id, worker, lessons, lessons.start)
    if not ok:
        return
    if not found:
        await abort(callback.message, state, user_id, worker, lessons, "На этой неделе занятий нет")
        return
    await state.set_state(LessonDone.choosing)
    await callback.message.answer("Выберите занятие:", reply_markup=kb.lessons_menu(found))


@router.callback_query(LessonDone.choosing, Pick.filter())
async def pick_lesson(callback: CallbackQuery, callback_data: Pick, state: FSMContext,
                      user_id: int, worker: BrowserWorker, lessons: LessonService):
    await callback.answer()
    await strip_keyboard(callback)
    message = callback.message
    await message.answer("⏳ Открываю занятие и форму «Провести»...")
    ok, info = await call(message, state, user_id, worker, lessons, lessons.open_lesson, callback_data.index)
    if not ok:
        return
    students = [
        {"id": r["id"], "name": r["name"], "writeoff": r["writeoff"]}
        for r in info["rows"]
        if r["writeoff"]
    ]
    await state.update_data(
        lesson=info["lesson"],
        students=students,
        student_actions=[],
        i=0,
        log=[],
        topic="",
        homework="",
    )
    await message.answer(form_summary(info))
    await ask_homework(message, state)  # порядок: анонс, тема, ученики


# --- ученики (после анонса и темы) --------------------------------------------
async def mark_absent(message: Message, state: FSMContext, user_id: int, worker, lessons) -> None:
    student = await current_student(state)
    ok, _ = await call(message, state, user_id, worker, lessons, lessons.student_absent, student["id"])
    if not ok:
        return
    await state.set_state(LessonDone.reason)
    await message.answer(f"{student['name']} отсутствует. Причина:", reply_markup=kb.reason_step())


@router.message(LessonDone.bonus, F.text)
async def bonus_text(message: Message, state: FSMContext, user_id: int,
                     worker: BrowserWorker, lessons: LessonService):
    text = message.text.strip().replace(",", ".")
    if text == "-":
        await mark_absent(message, state, user_id, worker, lessons)
        return
    if not BONUS_RE.fullmatch(text):
        await message.answer("Введите число (например 50), «-» для отсутствия или нажмите кнопку.")
        return
    student = await current_student(state)
    ok, _ = await call(message, state, user_id, worker, lessons, lessons.student_present, student["id"], text)
    if ok:
        await save_student_action(state, {
            "id": str(student["id"]),
            "name": student["name"],
            "present": True,
            "bonus": text,
            "excused": None,
            "note": None,
        })
        await add_log(state, f"{student['name']}: бонус {text}")
        await ask_note(message, state)


@router.callback_query(LessonDone.bonus, Step.filter(F.action == "skip"))
async def bonus_skip(callback: CallbackQuery, state: FSMContext, user_id: int,
                     worker: BrowserWorker, lessons: LessonService):
    await callback.answer()
    await strip_keyboard(callback)
    student = await current_student(state)
    ok, _ = await call(callback.message, state, user_id, worker, lessons, lessons.student_present, student["id"])
    if ok:
        await save_student_action(state, {
            "id": str(student["id"]),
            "name": student["name"],
            "present": True,
            "bonus": None,
            "excused": None,
            "note": None,
        })
        await add_log(state, f"{student['name']}: был, бонус не менялся")
        await ask_note(callback.message, state)


@router.callback_query(LessonDone.bonus, Step.filter(F.action == "absent"))
async def bonus_absent(callback: CallbackQuery, state: FSMContext, user_id: int,
                       worker: BrowserWorker, lessons: LessonService):
    await callback.answer()
    await strip_keyboard(callback)
    await mark_absent(callback.message, state, user_id, worker, lessons)


@router.callback_query(LessonDone.reason, Step.filter(F.action.in_({"excused", "unexcused"})))
async def reason(callback: CallbackQuery, callback_data: Step, state: FSMContext,
                 user_id: int, worker: BrowserWorker, lessons: LessonService):
    await callback.answer()
    await strip_keyboard(callback)
    excused = callback_data.action == "excused"
    student = await current_student(state)
    ok, _ = await call(
        callback.message, state, user_id, worker, lessons,
        lessons.student_reason, student["id"], excused,
    )
    if ok:
        await save_student_action(state, {
            "id": str(student["id"]),
            "name": student["name"],
            "present": False,
            "bonus": None,
            "excused": excused,
            "note": None,
        })
        kind = "уважительная" if excused else "неуважительная"
        await add_log(state, f"{student['name']}: отсутствует ({kind} причина)")
        await next_student(callback.message, state)


@router.message(LessonDone.note, F.text)
async def note_text(message: Message, state: FSMContext, user_id: int,
                    worker: BrowserWorker, lessons: LessonService):
    student = await current_student(state)
    ok, _ = await call(
        message, state, user_id, worker, lessons,
        lessons.student_note, student["id"], message.text.strip(),
    )
    if ok:
        await update_student_note_action(state, str(student["id"]), message.text.strip())
        await add_log(state, f"{student['name']}: примечание добавлено")
        await next_student(message, state)


@router.callback_query(LessonDone.note, Step.filter(F.action == "skip"))
async def note_skip(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await strip_keyboard(callback)
    await next_student(callback.message, state)


# --- анонс и тема (заполняются до учеников) -----------------------------------
@router.message(LessonDone.topic, F.text)
async def topic_text(message: Message, state: FSMContext, user_id: int,
                     worker: BrowserWorker, lessons: LessonService):
    ok, _ = await call(message, state, user_id, worker, lessons, lessons.topic, message.text.strip())
    if ok:
        await state.update_data(topic=message.text.strip())
        await ask_student(message, state)


@router.callback_query(LessonDone.topic, Step.filter(F.action == "skip"))
async def topic_skip(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await strip_keyboard(callback)
    await ask_student(callback.message, state)


@router.message(LessonDone.homework, F.text)
async def homework_text(message: Message, state: FSMContext, user_id: int,
                        worker: BrowserWorker, lessons: LessonService):
    ok, _ = await call(message, state, user_id, worker, lessons, lessons.homework, message.text.strip())
    if ok:
        await state.update_data(homework=message.text.strip())
        await ask_topic(message, state)


@router.callback_query(LessonDone.homework, Step.filter(F.action == "skip"))
async def homework_skip(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await strip_keyboard(callback)
    await ask_topic(callback.message, state)


# --- завершение ---------------------------------------------------------------
@router.callback_query(LessonDone.review, Step.filter(F.action == "save"))
async def save(callback: CallbackQuery, state: FSMContext, user_id: int,
               worker: BrowserWorker, lessons: LessonService):
    if not get_settings().allow_save:
        await callback.answer("Сохранение отключено (ALLOW_SAVE=0)", show_alert=True)
        return
    await callback.answer()
    await strip_keyboard(callback)
    ok, _ = await call(callback.message, state, user_id, worker, lessons, lessons.save)
    if ok:
        await callback.message.answer(
            "Нажал «Сохранить». Проверьте результат в браузере, затем завершите.",
            reply_markup=kb.review_step(allow_save=False, allow_schedule=False),
        )

async def _schedule_lesson_done(
    message: Message,
    state: FSMContext,
    user_id: int,
    worker: BrowserWorker,
    lessons: LessonService,
    announce_store: AnnouncementRepository,
    run_at,
) -> None:
    data = await state.get_data()
    lesson = data["lesson"]
    title = format_lesson_title(lesson)
    payload = {
        "homework": data.get("homework", ""),
        "topic": data.get("topic", ""),
        "students": data.get("student_actions", []),
    }
    task = announce_store.create(
        user_id=user_id,
        source="lesson_done",
        run_at=run_at,
        lesson=lesson,
        lesson_title=title,
        payload=payload,
    )
    await state.clear()
    with suppress(Exception):
        await worker.run(lessons.close, user_id)

    note = "" if get_settings().allow_save else "\n⚠️ В .env стоит ALLOW_SAVE=0 (тестовый режим без сохранения)."
    await message.answer(
        f"✅ Отправка урока и анонса запланирована (#{task.id})!\n"
        f"🕒 Когда: {format_run_at(task.run_at)}\n"
        f"📚 Урок: {task.lesson_title}\n"
        f"Текущая форма закрыта — в назначенное время бот сам заполнит и отправит её.{note}",
        reply_markup=kb.after_schedule_menu(),
    )

@router.callback_query(LessonDone.review, Step.filter(F.action == "schedule"))
async def ask_lesson_schedule_time(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await strip_keyboard(callback)
    await state.set_state(LessonDone.schedule_time)
    await callback.message.answer(
        "🕒 Когда отправить заполненную форму урока и анонс?\n"
        "Выберите кнопку или введите вручную (например: 18:30, завтра 10:00, 19.12 15:00, +30м):",
        reply_markup=kb.schedule_time_menu(cancel_for_announce=False, include_back_review=True),
    )


@router.callback_query(LessonDone.schedule_time, Step.filter(F.action == "back_review"))
async def back_to_lesson_review(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await strip_keyboard(callback)
    await show_review(callback.message, state)


@router.callback_query(LessonDone.schedule_time, SchedulePreset.filter())
async def picked_lesson_schedule_preset(
    callback: CallbackQuery,
    callback_data: SchedulePreset,
    state: FSMContext,
    user_id: int,
    worker: BrowserWorker,
    lessons: LessonService,
    announce_store: AnnouncementRepository,
):
    await callback.answer()
    await strip_keyboard(callback)
    run_at = resolve_preset(callback_data.preset)
    await _schedule_lesson_done(callback.message, state, user_id, worker, lessons, announce_store, run_at)


@router.message(LessonDone.schedule_time, F.text)
async def entered_lesson_schedule_time(
    message: Message,
    state: FSMContext,
    user_id: int,
    worker: BrowserWorker,
    lessons: LessonService,
    announce_store: AnnouncementRepository,
):
    try:
        run_at = parse_schedule_time(message.text)
    except ValueError as err:
        await message.answer(
            f"❌ {err}\nВведите время ещё раз или выберите кнопку:",
            reply_markup=kb.schedule_time_menu(cancel_for_announce=False, include_back_review=True),
        )
        return
    await _schedule_lesson_done(message, state, user_id, worker, lessons, announce_store, run_at)

@router.callback_query(Step.filter(F.action.in_({"cancel", "finish"})))
async def finish(callback: CallbackQuery, callback_data: Step, state: FSMContext,
                 user_id: int, user_role: str | None, worker: BrowserWorker, lessons: LessonService):
    await callback.answer()
    await strip_keyboard(callback)
    text = "Отменено, форма закрыта." if callback_data.action == "cancel" else "Готово, форма закрыта."
    await abort(callback.message, state, user_id, worker, lessons, text, role=user_role)


@router.callback_query(Step.filter())
async def stale_button(callback: CallbackQuery):
    """Кнопка от предыдущего шага: сейчас она ничего не делает."""
    await callback.answer("Эта кнопка уже неактуальна", show_alert=True)
