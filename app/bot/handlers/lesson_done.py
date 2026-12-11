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
from app.services.browser_worker import BrowserWorker
from app.services.lesson_service import LessonService

log = logging.getLogger(__name__)
router = Router(name="lesson_done")

BONUS_RE = re.compile(r"\d+(\.\d+)?")


# --- общие функции ----------------------------------------------------------
async def abort(message: Message, state: FSMContext, user_id: int, worker, lessons,
                text: str, keyboard=None) -> None:
    """Закрывает форму урока, сбрасывает диалог и возвращает в меню."""
    await state.clear()
    with suppress(Exception):
        await worker.run(lessons.close, user_id)
    await message.answer(text, reply_markup=keyboard or kb.main_menu())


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
async def begin(callback: CallbackQuery, state: FSMContext, user_id: int,
                worker: BrowserWorker, lessons: LessonService):
    await callback.answer()
    await state.clear()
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
    await state.update_data(students=students, i=0, log=[], topic="", homework="")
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
            reply_markup=kb.review_step(allow_save=False),
        )


@router.callback_query(Step.filter(F.action.in_({"cancel", "finish"})))
async def finish(callback: CallbackQuery, callback_data: Step, state: FSMContext,
                 user_id: int, worker: BrowserWorker, lessons: LessonService):
    await callback.answer()
    await strip_keyboard(callback)
    text = "Отменено, форма закрыта." if callback_data.action == "cancel" else "Готово, форма закрыта."
    await abort(callback.message, state, user_id, worker, lessons, text)


@router.callback_query(Step.filter())
async def stale_button(callback: CallbackQuery):
    """Кнопка от предыдущего шага: сейчас она ничего не делает."""
    await callback.answer("Эта кнопка уже неактуальна", show_alert=True)
