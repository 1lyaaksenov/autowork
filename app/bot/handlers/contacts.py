"""Контакт-листы администратора: списки ассистентов/тьюторов с Telegram ID, ролью, именем в CRM и сокращением."""
import math
import re

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, MessageOriginUser

from app.bot import keyboards as kb
from app.bot.callbacks import (
    ContactItemCb,
    ContactKindCb,
    ContactListCb,
    ContactPickUserCb,
    ContactRoleCb,
    Menu,
)
from app.bot.helpers import show, strip_keyboard
from app.bot.states import Contacts
from app.db import (
    LIST_KIND_ICONS,
    LIST_KIND_LABELS,
    ROLE_LABELS,
    VALID_LIST_KINDS,
    VALID_ROLES,
    ContactItem,
    ContactList,
    ContactRepository,
    UserRepository,
)
from app.services.lesson_service import LessonService

router = Router(name="contacts")

ADMIN_ONLY_TEXT = "Контакт-листы доступны только администратору."
BUSY_TEXT = "Сейчас идёт проведение урока. Закончите его или нажмите «Отмена»."
PAGE_SIZE = 8
USERNAME_RE = re.compile(r"^@?[A-Za-z][A-Za-z0-9_]{3,31}$")

TG_INPUT_PROMPT = (
    "Укажите Telegram контакта любым способом:\n"
    "• <b>перешлите сюда любое сообщение</b> от этого человека (бот сам достанет Telegram ID и @username);\n"
    "• отправьте числовой <b>Telegram ID</b> (например: <code>123456789</code>);\n"
    "• отправьте <code>@username</code> (или сразу <code>123456789 @username</code>)."
)


def _parse_tg_message(message: Message) -> tuple[int | None, str | None, str | None]:
    """Извлекает (tg_user_id, tg_peer, error) из пересланного сообщения или текста."""
    origin = message.forward_origin
    if origin is not None:
        if isinstance(origin, MessageOriginUser):
            sender = origin.sender_user
            peer = f"@{sender.username}" if sender.username else str(sender.id)
            return sender.id, peer, None
        return (
            None,
            None,
            "У этого пользователя в настройках приватности скрыта ссылка при пересылке — "
            "Telegram не передал его ID. Отправьте числовой Telegram ID или @username вручную.",
        )

    raw = (message.text or "").strip()
    if not raw:
        return None, None, "Отправьте числовой Telegram ID, @username или перешлите сообщение от контакта."

    tokens = raw.split()
    tg_id: int | None = None
    tg_peer: str | None = None

    for tok in tokens:
        if tok.isdigit():
            tg_id = int(tok)
        elif tok.startswith("-") and tok[1:].isdigit():
            tg_peer = tok
        elif USERNAME_RE.fullmatch(tok):
            tg_peer = tok if tok.startswith("@") else f"@{tok}"

    if tg_id is None and tg_peer is None:
        return (
            None,
            None,
            "Не удалось распознать Telegram ID или @username. "
            "Примеры: 123456789, @ivan_ivanov или 123456789 @ivan_ivanov.",
        )

    if tg_peer is None and tg_id is not None:
        tg_peer = str(tg_id)
    return tg_id, tg_peer, None


def _render_list_header(cl: ContactList, total_items: int, page: int, total_pages: int) -> str:
    icon = LIST_KIND_ICONS.get(cl.kind, "📁")
    kind_label = LIST_KIND_LABELS.get(cl.kind, cl.kind)
    page_info = f" (стр. {page + 1}/{total_pages})" if total_pages > 1 else ""
    lines = [
        f"{icon} Список: {cl.name}{page_info}",
        f"Тип: {kind_label} • Контактов: {total_items}",
    ]
    if total_items == 0:
        lines.append("\nСписок пока пуст. Добавьте контакт вручную или выберите из пользователей бота.")
    else:
        lines.append("\nВыберите контакт для просмотра или редактирования (⚠️ — не указан числовой Telegram ID):")
    return "\n".join(lines)


def _render_item_card(item: ContactItem, cl_name: str) -> str:
    role_label = ROLE_LABELS.get(item.role or "", "не указана")
    tg_id_str = str(item.effective_tg_id) if item.effective_tg_id else "не указан"
    peer_str = item.tg_peer if (item.tg_peer and item.tg_peer.startswith("@")) else "—"
    bot_status = "✅ заходил в бота" if item.target_user_id else "⏳ ещё не запускал бота"
    return "\n".join([
        f"👤 {item.label}",
        f"Список: {cl_name}",
        f"Роль: {role_label}",
        f"В CRM: {item.crm_name or 'не указано'}",
        f"Telegram ID: {tg_id_str}",
        f"Username: {peer_str}",
        f"Статус в боте: {bot_status}",
    ])


async def _show_lists(
    target: CallbackQuery | Message,
    state: FSMContext,
    user_id: int,
    contacts_repo: ContactRepository,
) -> None:
    await state.clear()
    lists = contacts_repo.list_lists(user_id)
    if lists:
        text = (
            f"📇 Контакт-листы ({len(lists)})\n\n"
            "Выберите список для просмотра и добавления контактов "
            "(для отправки анонсов через Pyrogram и поиска замены среди тьюторов):"
        )
    else:
        text = (
            "📇 Контакт-листов пока нет.\n\n"
            "Создайте список (например, «Ассистенты» или «Тьюторы на замену»), "
            "чтобы быстро выбирать получателей при рассылке анонсов и поиске замены."
        )
    markup = kb.contact_lists_menu(lists)
    if isinstance(target, CallbackQuery):
        await show(target, text, markup)
    else:
        await target.answer(text, reply_markup=markup)


async def _show_list_items(
    target: CallbackQuery | Message,
    state: FSMContext,
    user_id: int,
    contacts_repo: ContactRepository,
    list_id: int,
    page: int = 0,
) -> None:
    await state.clear()
    cl = contacts_repo.get_list(list_id, owner_id=user_id)
    if cl is None:
        await _show_lists(target, state, user_id, contacts_repo)
        return

    items = contacts_repo.list_items(list_id, owner_id=user_id)
    total_pages = max(1, math.ceil(len(items) / PAGE_SIZE))
    page = max(0, min(page, total_pages - 1))
    chunk = items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]

    text = _render_list_header(cl, len(items), page, total_pages)
    markup = kb.contact_list_items_menu(list_id, chunk, page, total_pages)
    if isinstance(target, CallbackQuery):
        await show(target, text, markup)
    else:
        await target.answer(text, reply_markup=markup)


# --- вход в раздел (только админ) -------------------------------------------
@router.message(Command("contacts"))
async def contacts_cmd(message: Message, state: FSMContext, user_id: int, is_admin: bool,
                       lessons: LessonService, contacts_repo: ContactRepository):
    if not is_admin:
        await message.answer(ADMIN_ONLY_TEXT)
        return
    if lessons.is_open(user_id):
        await message.answer(BUSY_TEXT)
        return
    await _show_lists(message, state, user_id, contacts_repo)


@router.callback_query(Menu.filter(F.action == "contacts"))
async def contacts_menu_btn(callback: CallbackQuery, state: FSMContext, user_id: int, is_admin: bool,
                            lessons: LessonService, contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    if lessons.is_open(user_id):
        await callback.answer(BUSY_TEXT, show_alert=True)
        return
    await callback.answer()
    await _show_lists(callback, state, user_id, contacts_repo)


@router.callback_query(ContactListCb.filter(F.action == "lists"))
async def back_to_lists(callback: CallbackQuery, state: FSMContext, user_id: int,
                        is_admin: bool, contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    await callback.answer()
    await _show_lists(callback, state, user_id, contacts_repo)


@router.callback_query(ContactListCb.filter(F.action == "view"))
async def open_contact_list(callback: CallbackQuery, callback_data: ContactListCb,
                            state: FSMContext, user_id: int, is_admin: bool,
                            contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    await callback.answer()
    await _show_list_items(callback, state, user_id, contacts_repo, callback_data.list_id, callback_data.page)


# --- создание, переименование и удаление списка -----------------------------
@router.callback_query(ContactListCb.filter(F.action == "new"))
async def start_create_list(callback: CallbackQuery, state: FSMContext, is_admin: bool):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    await callback.answer()
    await strip_keyboard(callback)
    await state.set_state(Contacts.create_list_name)
    await callback.message.answer(
        "Введите название нового контакт-листа (например: «Ассистенты», «Тьюторы на замену»):",
        reply_markup=kb.contact_cancel_menu(),
    )


@router.message(Contacts.create_list_name, F.text)
async def got_new_list_name(message: Message, state: FSMContext, is_admin: bool):
    if not is_admin:
        await state.clear()
        return
    name = " ".join(message.text.split())
    if not name or len(name) > 80:
        await message.answer("Название должно быть от 1 до 80 символов. Введите название:")
        return
    await state.update_data(new_list_name=name)
    await state.set_state(Contacts.create_list_kind)
    await message.answer(
        f"Список «{name}». Выберите его тип:",
        reply_markup=kb.contact_list_kind_menu(),
    )


@router.callback_query(Contacts.create_list_kind, ContactKindCb.filter(F.kind.in_(VALID_LIST_KINDS)))
async def got_new_list_kind(callback: CallbackQuery, callback_data: ContactKindCb,
                            state: FSMContext, user_id: int, is_admin: bool,
                            contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    data = await state.get_data()
    name = data.get("new_list_name")
    if not name:
        await callback.answer("Название списка утеряно, начните заново.", show_alert=True)
        await _show_lists(callback, state, user_id, contacts_repo)
        return
    await callback.answer("Список создан")
    cl = contacts_repo.create_list(owner_id=user_id, name=name, kind=callback_data.kind)
    await _show_list_items(callback, state, user_id, contacts_repo, cl.id, page=0)


@router.callback_query(ContactListCb.filter(F.action == "rename"))
async def start_rename_list(callback: CallbackQuery, callback_data: ContactListCb,
                            state: FSMContext, user_id: int, is_admin: bool,
                            contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    cl = contacts_repo.get_list(callback_data.list_id, owner_id=user_id)
    if cl is None:
        await callback.answer("Список не найден.", show_alert=True)
        return
    await callback.answer()
    await strip_keyboard(callback)
    await state.set_state(Contacts.rename_list)
    await state.update_data(list_id=cl.id, page=callback_data.page)
    await callback.message.answer(
        f"Текущее название: «{cl.name}».\nВведите новое название списка:",
        reply_markup=kb.contact_cancel_menu(cl.id, callback_data.page),
    )


@router.message(Contacts.rename_list, F.text)
async def got_renamed_list(message: Message, state: FSMContext, user_id: int,
                           is_admin: bool, contacts_repo: ContactRepository):
    if not is_admin:
        await state.clear()
        return
    name = " ".join(message.text.split())
    if not name or len(name) > 80:
        await message.answer("Название должно быть от 1 до 80 символов. Введите новое название:")
        return
    data = await state.get_data()
    list_id = data["list_id"]
    page = data.get("page", 0)
    contacts_repo.rename_list(list_id, user_id, name)
    await _show_list_items(message, state, user_id, contacts_repo, list_id, page=page)


@router.callback_query(ContactListCb.filter(F.action == "delete"))
async def delete_contact_list(callback: CallbackQuery, callback_data: ContactListCb,
                              state: FSMContext, user_id: int, is_admin: bool,
                              contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    deleted = contacts_repo.delete_list(callback_data.list_id, owner_id=user_id)
    await callback.answer("Список удалён 🗑" if deleted else "Список уже удалён")
    await _show_lists(callback, state, user_id, contacts_repo)


# --- добавление контакта из пользователей бота ------------------------------
@router.callback_query(ContactListCb.filter(F.action == "add_from_bot"))
async def show_bot_users_picker(callback: CallbackQuery, callback_data: ContactListCb,
                                user_id: int, is_admin: bool,
                                contacts_repo: ContactRepository, users_repo: UserRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    cl = contacts_repo.get_list(callback_data.list_id, owner_id=user_id)
    if cl is None:
        await callback.answer("Список не найден.", show_alert=True)
        return

    existing_ids = {
        it.effective_tg_id
        for it in contacts_repo.list_items(cl.id, owner_id=user_id)
        if it.effective_tg_id is not None
    }
    all_users = users_repo.list_by_role("assistant") + users_repo.list_by_role("tutor")
    seen_uids = {u.user_id for u in all_users}
    for uid in users_repo.list_active_user_ids(exclude_blocked=False):
        if uid not in seen_uids:
            rec = users_repo.get(uid)
            if rec is not None:
                all_users.append(rec)

    candidates = [u for u in all_users if u.user_id not in existing_ids]
    if cl.kind == "assistants":
        candidates.sort(key=lambda u: (u.role != "assistant", (u.crm_name or u.tg_full_name).lower()))
    elif cl.kind == "tutors":
        candidates.sort(key=lambda u: (u.role != "tutor", (u.crm_name or u.tg_full_name).lower()))
    else:
        candidates.sort(key=lambda u: (u.crm_name or u.tg_full_name).lower())

    await callback.answer()
    if not candidates:
        await show(
            callback,
            "Все пользователи, которые заходили в бота, уже есть в этом списке.\n"
            "Вы можете добавить нового человека вручную.",
            kb.contact_cancel_menu(cl.id, 0),
        )
        return

    total_pages = max(1, math.ceil(len(candidates) / PAGE_SIZE))
    page = max(0, min(callback_data.page, total_pages - 1))
    chunk = candidates[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    await show(
        callback,
        f"👥 Выберите пользователя бота для добавления в «{cl.name}»:\n"
        "(Telegram ID и @username подтянутся автоматически)",
        kb.contact_pick_bot_users_menu(cl.id, chunk, page, total_pages),
    )


@router.callback_query(ContactPickUserCb.filter())
async def picked_bot_user(callback: CallbackQuery, callback_data: ContactPickUserCb,
                          state: FSMContext, user_id: int, is_admin: bool,
                          users_repo: UserRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    rec = users_repo.get(callback_data.target_user_id)
    if rec is None:
        await callback.answer("Пользователь не найден.", show_alert=True)
        return
    await callback.answer()
    await strip_keyboard(callback)

    tg_peer = f"@{rec.tg_username}" if rec.tg_username else str(rec.user_id)
    await state.set_state(Contacts.add_label)
    await state.update_data(
        list_id=callback_data.list_id,
        page=0,
        preset_tg_id=rec.user_id,
        preset_tg_peer=tg_peer,
        preset_role=rec.role,
        preset_crm_name=rec.crm_name,
    )
    uname = f" (@{rec.tg_username})" if rec.tg_username else ""
    await callback.message.answer(
        f"Выбран пользователь: {rec.tg_full_name or rec.user_id}{uname}\n"
        f"Telegram ID: {rec.user_id}\n\n"
        "Как вы сокращённо его называете? (например: «Лиза», «Илья»):",
        reply_markup=kb.contact_cancel_menu(callback_data.list_id, 0),
    )


# --- добавление контакта вручную (пошагово) ---------------------------------
@router.callback_query(ContactListCb.filter(F.action == "add"))
async def start_add_manual(callback: CallbackQuery, callback_data: ContactListCb,
                           state: FSMContext, is_admin: bool):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    await callback.answer()
    await strip_keyboard(callback)
    await state.set_state(Contacts.add_label)
    await state.update_data(
        list_id=callback_data.list_id,
        page=callback_data.page,
        preset_tg_id=None,
        preset_tg_peer=None,
        preset_role=None,
        preset_crm_name=None,
    )
    await callback.message.answer(
        "Шаг 1/4 — Как вы сокращённо называете этого человека? (например: «Лиза», «Илья»):",
        reply_markup=kb.contact_cancel_menu(callback_data.list_id, callback_data.page),
    )


@router.message(Contacts.add_label, F.text)
async def got_add_label(message: Message, state: FSMContext, is_admin: bool):
    if not is_admin:
        await state.clear()
        return
    label = " ".join(message.text.split())
    if not label or len(label) > 60:
        await message.answer("Имя должно быть от 1 до 60 символов. Введите короткое имя:")
        return

    data = await state.get_data()
    list_id = data["list_id"]
    page = data.get("page", 0)
    await state.update_data(new_label=label)

    preset_role = data.get("preset_role")
    if preset_role in VALID_ROLES:
        await state.update_data(new_role=preset_role)
        await _ask_add_crm_name(message, state, list_id, page)
        return

    await state.set_state(Contacts.add_role)
    await message.answer(
        f"Шаг 2/4 — Выберите роль для «{label}»:",
        reply_markup=kb.contact_role_menu(list_id, page),
    )


@router.callback_query(Contacts.add_role, ContactRoleCb.filter(F.role.in_(VALID_ROLES)))
async def got_add_role(callback: CallbackQuery, callback_data: ContactRoleCb,
                       state: FSMContext, is_admin: bool):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    await callback.answer()
    await strip_keyboard(callback)
    data = await state.get_data()
    await state.update_data(new_role=callback_data.role)
    await _ask_add_crm_name(callback.message, state, data["list_id"], data.get("page", 0))


async def _ask_add_crm_name(message: Message, state: FSMContext, list_id: int, page: int) -> None:
    data = await state.get_data()
    preset_crm = data.get("preset_crm_name")
    hint = f"\nСейчас в профиле указано: {preset_crm}" if preset_crm else ""
    await state.set_state(Contacts.add_crm_name)
    await message.answer(
        "Шаг 3/4 — Как человек записан в CRM (Фамилия Имя, без «Т.»/«А.» и без отчества)?\n"
        f"Например: Тигилаури Елизавета или Аксенов Илья.{hint}",
        reply_markup=kb.contact_skip_crm_menu(list_id, page),
    )


async def _finish_or_ask_tg(
    message: Message,
    state: FSMContext,
    user_id: int,
    contacts_repo: ContactRepository,
    crm_name: str | None,
) -> None:
    data = await state.get_data()
    list_id = data["list_id"]
    page = data.get("page", 0)
    await state.update_data(new_crm_name=crm_name)

    preset_tg_id = data.get("preset_tg_id")
    preset_tg_peer = data.get("preset_tg_peer")
    if preset_tg_id is not None:
        try:
            item = contacts_repo.add_item(
                list_id=list_id,
                owner_id=user_id,
                label=data["new_label"],
                role=data["new_role"],
                crm_name=crm_name,
                tg_user_id=preset_tg_id,
                tg_peer=preset_tg_peer,
            )
        except ValueError as err:
            await state.clear()
            await message.answer(f"❌ {err}")
            await _show_list_items(message, state, user_id, contacts_repo, list_id, page=page)
            return

        cl = contacts_repo.get_list(list_id, owner_id=user_id)
        await state.clear()
        await message.answer(
            f"✅ Контакт добавлен!\n\n{_render_item_card(item, cl.name if cl else '')}",
            reply_markup=kb.contact_item_detail_menu(item, page=page),
        )
        return

    await state.set_state(Contacts.add_tg)
    await message.answer(
        f"Шаг 4/4 — {TG_INPUT_PROMPT}",
        parse_mode="HTML",
        reply_markup=kb.contact_cancel_menu(list_id, page),
    )


@router.message(Contacts.add_crm_name, F.text)
async def got_add_crm_name(message: Message, state: FSMContext, user_id: int,
                           is_admin: bool, contacts_repo: ContactRepository):
    if not is_admin:
        await state.clear()
        return
    await _finish_or_ask_tg(message, state, user_id, contacts_repo, message.text.strip())


@router.callback_query(Contacts.add_crm_name, ContactListCb.filter(F.action == "skip_crm"))
async def skip_add_crm_name(callback: CallbackQuery, state: FSMContext, user_id: int,
                            is_admin: bool, contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    await callback.answer()
    await strip_keyboard(callback)
    data = await state.get_data()
    await _finish_or_ask_tg(callback.message, state, user_id, contacts_repo, data.get("preset_crm_name"))


@router.message(Contacts.add_tg)
async def got_add_tg(message: Message, state: FSMContext, user_id: int,
                     is_admin: bool, contacts_repo: ContactRepository):
    if not is_admin:
        await state.clear()
        return
    data = await state.get_data()
    list_id = data["list_id"]
    page = data.get("page", 0)

    tg_id, tg_peer, err = _parse_tg_message(message)
    if err:
        await message.answer(
            f"❌ {err}\n\n{TG_INPUT_PROMPT}",
            parse_mode="HTML",
            reply_markup=kb.contact_cancel_menu(list_id, page),
        )
        return

    try:
        item = contacts_repo.add_item(
            list_id=list_id,
            owner_id=user_id,
            label=data["new_label"],
            role=data["new_role"],
            crm_name=data.get("new_crm_name"),
            tg_user_id=tg_id,
            tg_peer=tg_peer,
        )
    except ValueError as exc:
        await message.answer(
            f"❌ {exc}",
            reply_markup=kb.contact_cancel_menu(list_id, page),
        )
        return

    cl = contacts_repo.get_list(list_id, owner_id=user_id)
    await state.clear()
    await message.answer(
        f"✅ Контакт добавлен!\n\n{_render_item_card(item, cl.name if cl else '')}",
        reply_markup=kb.contact_item_detail_menu(item, page=page),
    )


# --- карточка контакта, редактирование и удаление ---------------------------
@router.callback_query(ContactItemCb.filter(F.action == "view"))
async def view_contact_item(callback: CallbackQuery, callback_data: ContactItemCb,
                            user_id: int, is_admin: bool, contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    item = contacts_repo.get_item(callback_data.item_id, owner_id=user_id)
    if item is None:
        await callback.answer("Контакт не найден или уже удалён.", show_alert=True)
        return
    cl = contacts_repo.get_list(item.list_id, owner_id=user_id)
    await callback.answer()
    await show(
        callback,
        _render_item_card(item, cl.name if cl else ""),
        kb.contact_item_detail_menu(item, page=callback_data.page),
    )


@router.callback_query(ContactItemCb.filter(F.action == "edit_label"))
async def start_edit_label(callback: CallbackQuery, callback_data: ContactItemCb,
                           state: FSMContext, user_id: int, is_admin: bool,
                           contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    item = contacts_repo.get_item(callback_data.item_id, owner_id=user_id)
    if item is None:
        await callback.answer("Контакт не найден.", show_alert=True)
        return
    await callback.answer()
    await strip_keyboard(callback)
    await state.set_state(Contacts.edit_label)
    await state.update_data(item_id=item.id, list_id=item.list_id, page=callback_data.page)
    await callback.message.answer(
        f"Текущее короткое имя: {item.label}\nВведите новое короткое имя:",
        reply_markup=kb.contact_cancel_menu(item.list_id, callback_data.page),
    )


@router.message(Contacts.edit_label, F.text)
async def got_edit_label(message: Message, state: FSMContext, user_id: int,
                         is_admin: bool, contacts_repo: ContactRepository):
    if not is_admin:
        await state.clear()
        return
    label = " ".join(message.text.split())
    if not label or len(label) > 60:
        await message.answer("Имя должно быть от 1 до 60 символов. Введите новое имя:")
        return
    data = await state.get_data()
    page = data.get("page", 0)
    updated = contacts_repo.update_item(data["item_id"], user_id, label=label)
    await state.clear()
    if updated is None:
        await message.answer("Контакт не найден.")
        await _show_lists(message, state, user_id, contacts_repo)
        return
    cl = contacts_repo.get_list(updated.list_id, owner_id=user_id)
    await message.answer(
        f"✅ Короткое имя обновлено!\n\n{_render_item_card(updated, cl.name if cl else '')}",
        reply_markup=kb.contact_item_detail_menu(updated, page=page),
    )


@router.callback_query(ContactItemCb.filter(F.action == "edit_crm"))
async def start_edit_crm(callback: CallbackQuery, callback_data: ContactItemCb,
                         state: FSMContext, user_id: int, is_admin: bool,
                         contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    item = contacts_repo.get_item(callback_data.item_id, owner_id=user_id)
    if item is None:
        await callback.answer("Контакт не найден.", show_alert=True)
        return
    await callback.answer()
    await strip_keyboard(callback)
    await state.set_state(Contacts.edit_crm_name)
    await state.update_data(item_id=item.id, list_id=item.list_id, page=callback_data.page)
    await callback.message.answer(
        f"Текущее имя в CRM: {item.crm_name or 'не указано'}\n"
        "Введите имя как в CRM («Фамилия Имя», без «Т.»/«А.» и отчества):",
        reply_markup=kb.contact_edit_crm_menu(item.list_id, item.id, callback_data.page),
    )


@router.message(Contacts.edit_crm_name, F.text)
async def got_edit_crm(message: Message, state: FSMContext, user_id: int,
                       is_admin: bool, contacts_repo: ContactRepository):
    if not is_admin:
        await state.clear()
        return
    data = await state.get_data()
    page = data.get("page", 0)
    updated = contacts_repo.update_item(data["item_id"], user_id, crm_name=message.text.strip())
    await state.clear()
    if updated is None:
        await message.answer("Контакт не найден.")
        await _show_lists(message, state, user_id, contacts_repo)
        return
    cl = contacts_repo.get_list(updated.list_id, owner_id=user_id)
    await message.answer(
        f"✅ Имя в CRM обновлено!\n\n{_render_item_card(updated, cl.name if cl else '')}",
        reply_markup=kb.contact_item_detail_menu(updated, page=page),
    )


@router.callback_query(ContactItemCb.filter(F.action == "clear_crm"))
async def clear_edit_crm(callback: CallbackQuery, callback_data: ContactItemCb,
                         state: FSMContext, user_id: int, is_admin: bool,
                         contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    await callback.answer("Имя в CRM очищено")
    await state.clear()
    updated = contacts_repo.update_item(callback_data.item_id, user_id, crm_name=None)
    if updated is None:
        await _show_lists(callback, state, user_id, contacts_repo)
        return
    cl = contacts_repo.get_list(updated.list_id, owner_id=user_id)
    await show(
        callback,
        _render_item_card(updated, cl.name if cl else ""),
        kb.contact_item_detail_menu(updated, page=callback_data.page),
    )


@router.callback_query(ContactItemCb.filter(F.action == "edit_role"))
async def start_edit_role(callback: CallbackQuery, callback_data: ContactItemCb,
                          state: FSMContext, user_id: int, is_admin: bool,
                          contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    item = contacts_repo.get_item(callback_data.item_id, owner_id=user_id)
    if item is None:
        await callback.answer("Контакт не найден.", show_alert=True)
        return
    await callback.answer()
    await state.set_state(Contacts.edit_role)
    await state.update_data(item_id=item.id, list_id=item.list_id, page=callback_data.page)
    await show(
        callback,
        f"Выберите новую роль для «{item.label}»:",
        kb.contact_role_menu(item.list_id, callback_data.page),
    )


@router.callback_query(Contacts.edit_role, ContactRoleCb.filter(F.role.in_(VALID_ROLES)))
async def got_edit_role(callback: CallbackQuery, callback_data: ContactRoleCb,
                        state: FSMContext, user_id: int, is_admin: bool,
                        contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    data = await state.get_data()
    page = data.get("page", 0)
    updated = contacts_repo.update_item(data["item_id"], user_id, role=callback_data.role)
    await state.clear()
    await callback.answer("Роль обновлена")
    if updated is None:
        await _show_lists(callback, state, user_id, contacts_repo)
        return
    cl = contacts_repo.get_list(updated.list_id, owner_id=user_id)
    await show(
        callback,
        _render_item_card(updated, cl.name if cl else ""),
        kb.contact_item_detail_menu(updated, page=page),
    )


@router.callback_query(ContactItemCb.filter(F.action == "edit_tg"))
async def start_edit_tg(callback: CallbackQuery, callback_data: ContactItemCb,
                        state: FSMContext, user_id: int, is_admin: bool,
                        contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    item = contacts_repo.get_item(callback_data.item_id, owner_id=user_id)
    if item is None:
        await callback.answer("Контакт не найден.", show_alert=True)
        return
    await callback.answer()
    await strip_keyboard(callback)
    await state.set_state(Contacts.edit_tg)
    await state.update_data(item_id=item.id, list_id=item.list_id, page=callback_data.page)
    await callback.message.answer(
        f"Обновление Telegram для «{item.label}».\n\n{TG_INPUT_PROMPT}",
        parse_mode="HTML",
        reply_markup=kb.contact_cancel_menu(item.list_id, callback_data.page),
    )


@router.message(Contacts.edit_tg)
async def got_edit_tg(message: Message, state: FSMContext, user_id: int,
                      is_admin: bool, contacts_repo: ContactRepository):
    if not is_admin:
        await state.clear()
        return
    data = await state.get_data()
    list_id = data["list_id"]
    page = data.get("page", 0)

    tg_id, tg_peer, err = _parse_tg_message(message)
    if err:
        await message.answer(
            f"❌ {err}\n\n{TG_INPUT_PROMPT}",
            parse_mode="HTML",
            reply_markup=kb.contact_cancel_menu(list_id, page),
        )
        return

    try:
        updated = contacts_repo.update_item(
            data["item_id"],
            user_id,
            tg_user_id=tg_id,
            tg_peer=tg_peer,
        )
    except ValueError as exc:
        await message.answer(
            f"❌ {exc}",
            reply_markup=kb.contact_cancel_menu(list_id, page),
        )
        return

    await state.clear()
    if updated is None:
        await message.answer("Контакт не найден.")
        await _show_lists(message, state, user_id, contacts_repo)
        return
    cl = contacts_repo.get_list(updated.list_id, owner_id=user_id)
    await message.answer(
        f"✅ Telegram обновлён!\n\n{_render_item_card(updated, cl.name if cl else '')}",
        reply_markup=kb.contact_item_detail_menu(updated, page=page),
    )


@router.callback_query(ContactItemCb.filter(F.action == "delete"))
async def delete_contact_item(callback: CallbackQuery, callback_data: ContactItemCb,
                              state: FSMContext, user_id: int, is_admin: bool,
                              contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    deleted = contacts_repo.delete_item(callback_data.item_id, owner_id=user_id)
    await callback.answer("Контакт удалён 🗑" if deleted else "Контакт уже удалён")
    await _show_list_items(
        callback, state, user_id, contacts_repo, callback_data.list_id, page=callback_data.page
    )


# --- отмена и устаревшие кнопки ---------------------------------------------
@router.callback_query(ContactListCb.filter(F.action == "cancel"))
async def cancel_contacts_flow(callback: CallbackQuery, callback_data: ContactListCb,
                               state: FSMContext, user_id: int, is_admin: bool,
                               contacts_repo: ContactRepository):
    if not is_admin:
        await callback.answer(ADMIN_ONLY_TEXT, show_alert=True)
        return
    await callback.answer()
    if callback_data.list_id:
        await _show_list_items(
            callback, state, user_id, contacts_repo, callback_data.list_id, page=callback_data.page
        )
    else:
        await _show_lists(callback, state, user_id, contacts_repo)


@router.callback_query(ContactListCb.filter())
@router.callback_query(ContactItemCb.filter())
@router.callback_query(ContactKindCb.filter())
@router.callback_query(ContactRoleCb.filter())
@router.callback_query(ContactPickUserCb.filter())
async def stale_contacts_button(callback: CallbackQuery):
    await callback.answer("Эта кнопка уже неактуальна", show_alert=True)
