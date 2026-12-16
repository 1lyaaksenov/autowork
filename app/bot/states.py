"""Состояния диалогов бота."""
from aiogram.fsm.state import State, StatesGroup


class Auth(StatesGroup):
    email = State()     # логин (email)
    password = State()  # пароль (сообщение удаляется сразу)
    code = State()      # код подтверждения с почты (2FA)


class LessonDone(StatesGroup):
    choosing = State()       # выбор занятия
    bonus = State()          # бонус ученику или «отсутствует»
    reason = State()         # причина отсутствия
    note = State()           # примечание ученику
    topic = State()          # тема занятия
    homework = State()       # анонс (домашнее задание)
    review = State()         # форма заполнена, ждём решения
    schedule_time = State()  # выбор времени отложенной отправки формы урока


class Announce(StatesGroup):
    choosing = State()         # выбор урока в календаре
    homework = State()         # текст анонса
    topic = State()            # тема занятия (опционально)
    delivery = State()         # отправить сейчас или отложить
    schedule_time = State()    # ввод времени для новой отложенной отправки
    reschedule_time = State()  # ввод нового времени для переноса задачи



class Report(StatesGroup):
    absent_reason = State()  # причина отсутствия конкретного ученика (для ассистента)
    good_news = State()      # хорошие новости / победы (или достижения для ассистента)
    comment = State()        # комментарии (или проблемы в группе для ассистента)
    confirm = State()      # проверка отчёта перед отправкой
    edit_text = State()    # ручное редактирование всего текста отчёта
    tg_phone = State()     # номер телефона для Pyrogram (если нет сессии)
    tg_code = State()      # код из Telegram для Pyrogram
    tg_password = State()  # облачный пароль Telegram (если включён)

class Notes(StatesGroup):
    create_text = State()         # текст новой личной заметки
    create_global_text = State()  # текст общей заметки от админа для всех
    edit_text = State()           # новый текст при редактировании заметки
