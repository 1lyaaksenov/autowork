"""Состояния диалогов бота."""
from aiogram.fsm.state import State, StatesGroup


class Auth(StatesGroup):
    email = State()     # логин (email)
    password = State()  # пароль (сообщение удаляется сразу)
    code = State()      # код подтверждения с почты (2FA)


class LessonDone(StatesGroup):
    choosing = State()  # выбор занятия
    bonus = State()     # бонус ученику или «отсутствует»
    reason = State()    # причина отсутствия
    note = State()      # примечание ученику
    topic = State()     # тема занятия
    homework = State()  # анонс (домашнее задание)
    review = State()    # форма заполнена, ждём решения


class Report(StatesGroup):
    good_news = State()    # хорошие новости / победы
    comment = State()      # комментарии по уроку
    confirm = State()      # проверка отчёта перед отправкой
    edit_text = State()    # ручное редактирование всего текста отчёта
    tg_phone = State()     # номер телефона для Pyrogram (если нет сессии)
    tg_code = State()      # код из Telegram для Pyrogram
    tg_password = State()  # облачный пароль Telegram (если включён)

