"""Данные кнопок (callback_data)."""
from aiogram.filters.callback_data import CallbackData


class Menu(CallbackData, prefix="menu"):
    action: str  # menu, next_lesson, week, done, report, announce, notes, role, login, logout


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
