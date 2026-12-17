"""Данные кнопок (callback_data)."""
from aiogram.filters.callback_data import CallbackData


class Menu(CallbackData, prefix="menu"):
    action: str  # menu, next_lesson, week, done, report, announce, notes, contacts, role, login, logout


class Role(CallbackData, prefix="role"):
    value: str  # tutor, assistant


class Week(CallbackData, prefix="week"):
    monday: str = ""  # ГГГГ-ММ-ДД понедельника; пусто - ближайшая неделя


class Pick(CallbackData, prefix="pick"):
    index: int  # номер занятия в списке


class Step(CallbackData, prefix="step"):
    # absent, skip, excused, unexcused, cancel, save, schedule, back_review, finish
    action: str


class ReportStep(CallbackData, prefix="rep"):
    # skip, skip_lesson, send, edit_text, back_confirm, restart, cancel
    action: str


class AnnounceStep(CallbackData, prefix="ann"):
    # new, list, back_list, skip_topic, send_now, schedule, cancel
    action: str


class AnnounceWeek(CallbackData, prefix="annw"):
    monday: str = ""


class AnnouncePick(CallbackData, prefix="annp"):
    index: int


class AnnounceTask(CallbackData, prefix="annt"):
    task_id: int
    action: str = "view"  # view, reschedule, cancel


class SchedulePreset(CallbackData, prefix="schp"):
    preset: str  # +15m, +1h, today18, tomorrow10


class NoteMenu(CallbackData, prefix="nm"):
    action: str  # list, new, new_global, cancel
    page: int = 0


class NoteItemCb(CallbackData, prefix="ni"):
    note_id: int
    action: str = "view"  # view, toggle, edit, delete
    page: int = 0


class ContactListCb(CallbackData, prefix="cl"):
    # lists, new, view, rename, delete, add, add_from_bot, skip_crm, cancel
    action: str
    list_id: int = 0
    page: int = 0


class ContactKindCb(CallbackData, prefix="ck"):
    kind: str  # assistants, tutors, custom


class ContactRoleCb(CallbackData, prefix="cr"):
    role: str  # tutor, assistant


class ContactItemCb(CallbackData, prefix="ci"):
    # view, edit_label, edit_crm, clear_crm, edit_role, edit_tg, delete
    action: str
    list_id: int = 0
    item_id: int = 0
    page: int = 0


class ContactPickUserCb(CallbackData, prefix="cu"):
    list_id: int
    target_user_id: int
    page: int = 0
