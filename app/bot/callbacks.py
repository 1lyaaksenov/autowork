"""Данные кнопок (callback_data)."""
from aiogram.filters.callback_data import CallbackData


class Menu(CallbackData, prefix="menu"):
    action: str  # menu, next_lesson, week, done, report, announce, login, logout


class Week(CallbackData, prefix="week"):
    monday: str = ""  # ГГГГ-ММ-ДД понедельника; пусто - ближайшая неделя


class Pick(CallbackData, prefix="pick"):
    index: int  # номер занятия в списке


class Step(CallbackData, prefix="step"):
    # absent, skip, excused, unexcused, cancel, save, finish
    action: str


class ReportStep(CallbackData, prefix="rep"):
    # skip, skip_lesson, send, edit_text, back_confirm, restart, cancel
    action: str


