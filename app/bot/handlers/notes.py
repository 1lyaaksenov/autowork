"""Личные и общие (админские) заметки с отметкой выполнения, редактированием и удалением."""
import logging
import math
from contextlib import suppress
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramForbiddenError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import keyboards as kb
from app.bot.callbacks import Menu, NoteItemCb, NoteMenu
from app.bot.helpers import show, strip_keyboard
from app.bot.states import Notes
from app.services.lesson_service import LessonService
from app.db import NoteItem, NotesRepository, UserRepository

log = logging.getLogger(__name__)
router = Router(name="notes")

BUSY_TEXT = "Сейчас идёт проведение урока. Закончите его или нажмите «Отмена»."
PAGE_SIZE = 8
MAX_NOTE_LEN = 3500


def _fmt_dt(iso_str: str) -> str:
    try:
        return datetime.fromisoformat(iso_str).strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return iso_str


def _render_list(notes: list[NoteItem], page: int) -> tuple[str, list[NoteItem], int, int]:
    total = len(notes)
    total_pages = max(1, math.ceil(total / PAGE_SIZE))
    page = max(0, min(page, total_pages - 1))
    chunk = notes[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]

    if not total:
        return "📝 Заметок пока нет.\nНажмите «➕ Новая заметка», чтобы добавить первую.", [], 0, 1

    active = sum(1 for n in notes if not n.done)
    done = total - active
    page_info = f"  (стр. {page + 1}/{total_pages})" if total_pages > 1 else ""
    text = (
        f"📝 Ваши заметки{page_info}\n"
        f"Активных: {active} • Выполненных: {done}\n\n"
        "📢 — общая заметка от админа • ⬜️ — активна • ✅ — выполнена\n"
        "Выберите заметку, чтобы открыть, отметить выполненной, изменить или удалить:"
    )
    return text, chunk, page, total_pages


def _render_note_card(note: NoteItem, is_admin: bool) -> str:
    kind = "📢 Общая заметка (для всех)" if note.is_global else "📝 Личная заметка"
    status = "✅ Выполнена" if note.done else "⬜️ Не выполнена"
    lines = [
        f"{kind}  #{note.id}",
        f"Статус: {status}",
    ]
    if note.is_global and is_admin:
        lines.append(f"Отметили выполненной: {note.done_count}")
    lines.extend([
        f"Обновлена: {_fmt_dt(note.updated_at)}",
        "",
        note.text,
    ])
    return "\n".join(lines)


async def _show_notes_list(
    target: CallbackQuery | Message,
    state: FSMContext,
    user_id: int,
    is_admin: bool,
    notes_store: NotesRepository,
    page: int = 0,
) -> None:
    await state.clear()
    notes = notes_store.list_notes(user_id)
    text, chunk, page, total_pages = _render_list(notes, page)
    markup = kb.notes_list_menu(chunk, is_admin=is_admin, page=page, total_pages=total_pages)
    if isinstance(target, CallbackQuery):
        await show(target, text, markup)
    else:
        await target.answer(text, reply_markup=markup)


# --- открытие списка заметок ------------------------------------------------
@router.message(Command("notes"))
async def notes_cmd(message: Message, state: FSMContext, user_id: int, is_admin: bool,
                    lessons: LessonService, notes_store: NotesRepository):
    if lessons.is_open(user_id):
        await message.answer(BUSY_TEXT)
        return
    await _show_notes_list(message, state, user_id, is_admin, notes_store, page=0)


@router.callback_query(Menu.filter(F.action == "notes"))
async def notes_menu_btn(callback: CallbackQuery, state: FSMContext, user_id: int, is_admin: bool,
                         lessons: LessonService, notes_store: NotesRepository):
    if lessons.is_open(user_id):
        await callback.answer(BUSY_TEXT, show_alert=True)
        return
    await callback.answer()
    await _show_notes_list(callback, state, user_id, is_admin, notes_store, page=0)


@router.callback_query(NoteMenu.filter(F.action == "list"))
async def notes_page_btn(callback: CallbackQuery, callback_data: NoteMenu, state: FSMContext,
                         user_id: int, is_admin: bool, notes_store: NotesRepository):
    await callback.answer()
    await _show_notes_list(callback, state, user_id, is_admin, notes_store, page=callback_data.page)


# --- создание личной заметки ------------------------------------------------
@router.callback_query(NoteMenu.filter(F.action == "new"))
async def start_new_note(callback: CallbackQuery, callback_data: NoteMenu, state: FSMContext):
    await callback.answer()
    await strip_keyboard(callback)
    await state.set_state(Notes.create_text)
    await state.update_data(notes_page=callback_data.page)
    await callback.message.answer(
        "Введите текст новой личной заметки:",
        reply_markup=kb.notes_cancel_menu(callback_data.page),
    )


@router.message(Notes.create_text, F.text)
async def got_new_note_text(message: Message, state: FSMContext, user_id: int, is_admin: bool,
                            notes_store: NotesRepository):
    text = message.text.strip()
    if not text:
        await message.answer("Текст заметки не может быть пустым. Введите текст:")
        return
    if len(text) > MAX_NOTE_LEN:
        await message.answer(f"Слишком длинный текст (максимум {MAX_NOTE_LEN} символов). Сократите и отправьте снова:")
        return

    note = notes_store.create_personal(user_id, text)
    await state.clear()
    await message.answer(
        f"✅ Заметка создана!\n\n{_render_note_card(note, is_admin)}",
        reply_markup=kb.note_detail_menu(note, is_admin=is_admin, page=0),
    )


# --- создание общей заметки для всех (только админ) -------------------------
@router.callback_query(NoteMenu.filter(F.action == "new_global"))
async def start_new_global_note(callback: CallbackQuery, callback_data: NoteMenu,
                                state: FSMContext, is_admin: bool):
    if not is_admin:
        await callback.answer("Создавать общие заметки может только администратор.", show_alert=True)
        return
    await callback.answer()
    await strip_keyboard(callback)
    await state.set_state(Notes.create_global_text)
    await state.update_data(notes_page=callback_data.page)
    await callback.message.answer(
        "📢 Введите текст общей заметки — она появится у всех пользователей бота:",
        reply_markup=kb.notes_cancel_menu(callback_data.page),
    )


@router.message(Notes.create_global_text, F.text)
async def got_new_global_note_text(message: Message, state: FSMContext, user_id: int,
                                   is_admin: bool, notes_store: NotesRepository,
                                   users_repo: UserRepository, bot: Bot):
    if not is_admin:
        await state.clear()
        await message.answer("Нет прав для создания общей заметки.")
        return

    text = message.text.strip()
    if not text:
        await message.answer("Текст заметки не может быть пустым. Введите текст:")
        return
    if len(text) > MAX_NOTE_LEN:
        await message.answer(f"Слишком длинный текст (максимум {MAX_NOTE_LEN} символов). Сократите и отправьте снова:")
        return

    note = notes_store.create_global(user_id, text)
    await state.clear()

    notified = 0
    for target_uid in users_repo.list_active_user_ids():
        if target_uid == user_id:
            continue
        try:
            await bot.send_message(
                target_uid,
                f"📢 Новая общая заметка от администратора:\n\n{note.text}",
                reply_markup=kb.note_detail_menu(note, is_admin=False, page=0),
            )
            notified += 1
        except TelegramForbiddenError:
            users_repo.mark_bot_blocked(target_uid, True)
        except Exception:
            log.debug("Не удалось отправить уведомление о заметке user=%d", target_uid)


# --- просмотр, выполнение, редактирование, удаление -------------------------
@router.callback_query(NoteItemCb.filter(F.action == "view"))
async def view_note(callback: CallbackQuery, callback_data: NoteItemCb, user_id: int,
                    is_admin: bool, notes_store: NotesRepository):
    note = notes_store.get_note(callback_data.note_id, user_id)
    if note is None:
        await callback.answer("Заметка не найдена или уже удалена.", show_alert=True)
        return
    await callback.answer()
    await show(
        callback,
        _render_note_card(note, is_admin),
        kb.note_detail_menu(note, is_admin=is_admin, page=callback_data.page),
    )


@router.callback_query(NoteItemCb.filter(F.action == "toggle"))
async def toggle_note_done(callback: CallbackQuery, callback_data: NoteItemCb, user_id: int,
                           is_admin: bool, notes_store: NotesRepository):
    note = notes_store.toggle_done(callback_data.note_id, user_id)
    if note is None:
        await callback.answer("Заметка не найдена или уже удалена.", show_alert=True)
        return
    await callback.answer("Отмечено как выполненная ✅" if note.done else "Возвращено в активные ⬜️")
    await show(
        callback,
        _render_note_card(note, is_admin),
        kb.note_detail_menu(note, is_admin=is_admin, page=callback_data.page),
    )


@router.callback_query(NoteItemCb.filter(F.action == "edit"))
async def start_edit_note(callback: CallbackQuery, callback_data: NoteItemCb, state: FSMContext,
                          user_id: int, is_admin: bool, notes_store: NotesRepository):
    note = notes_store.get_note(callback_data.note_id, user_id)
    if note is None:
        await callback.answer("Заметка не найдена или уже удалена.", show_alert=True)
        return
    if note.is_global and not is_admin:
        await callback.answer("Изменять общую заметку может только администратор.", show_alert=True)
        return

    await callback.answer()
    await strip_keyboard(callback)
    await state.set_state(Notes.edit_text)
    await state.update_data(edit_note_id=note.id, notes_page=callback_data.page)
    await callback.message.answer(
        f"Текущий текст заметки #{note.id}:\n\n{note.text}\n\n"
        "Отправьте новый текст заметки:",
        reply_markup=kb.notes_cancel_menu(callback_data.page),
    )


@router.message(Notes.edit_text, F.text)
async def got_edited_note_text(message: Message, state: FSMContext, user_id: int,
                               is_admin: bool, notes_store: NotesRepository):
    text = message.text.strip()
    if not text:
        await message.answer("Текст заметки не может быть пустым. Введите новый текст:")
        return
    if len(text) > MAX_NOTE_LEN:
        await message.answer(f"Слишком длинный текст (максимум {MAX_NOTE_LEN} символов). Сократите и отправьте снова:")
        return

    data = await state.get_data()
    note_id = data.get("edit_note_id")
    page = data.get("notes_page", 0)
    updated = notes_store.update_text(note_id, user_id, is_admin, text) if note_id else None
    await state.clear()

    if updated is None:
        await message.answer("Не удалось изменить заметку (возможно, она уже удалена).")
        await _show_notes_list(message, state, user_id, is_admin, notes_store, page=page)
        return

    await message.answer(
        f"✅ Заметка обновлена!\n\n{_render_note_card(updated, is_admin)}",
        reply_markup=kb.note_detail_menu(updated, is_admin=is_admin, page=page),
    )


@router.callback_query(NoteItemCb.filter(F.action == "delete"))
async def delete_note(callback: CallbackQuery, callback_data: NoteItemCb, state: FSMContext,
                      user_id: int, is_admin: bool, notes_store: NotesRepository):
    outcome = notes_store.delete_note(callback_data.note_id, user_id, is_admin)
    if outcome is None:
        await callback.answer("Заметка уже удалена.", show_alert=True)
    elif outcome == "deleted_global":
        await callback.answer("Общая заметка удалена для всех 🗑")
    elif outcome == "hidden":
        await callback.answer("Общая заметка скрыта у вас 🙈")
    else:
        await callback.answer("Заметка удалена 🗑")
    await _show_notes_list(callback, state, user_id, is_admin, notes_store, page=callback_data.page)


# --- отмена и устаревшие кнопки ---------------------------------------------
@router.callback_query(NoteMenu.filter(F.action == "cancel"))
async def cancel_notes_flow(callback: CallbackQuery, callback_data: NoteMenu, state: FSMContext,
                            user_id: int, is_admin: bool, notes_store: NotesRepository):
    await callback.answer()
    await _show_notes_list(callback, state, user_id, is_admin, notes_store, page=callback_data.page)


@router.callback_query(NoteMenu.filter())
@router.callback_query(NoteItemCb.filter())
async def stale_notes_button(callback: CallbackQuery):
    await callback.answer("Эта кнопка уже неактуальна", show_alert=True)
