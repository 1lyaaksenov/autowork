"""Проведение урока: форма живёт в изолированной вкладке пользователя между сообщениями.

Все методы синхронные и вызываются через BrowserWorker.run(...).
"""
import logging
from dataclasses import dataclass, field
from datetime import date

from app.crm import lesson_form
from app.crm.browser import CrmBrowser
from app.crm.calendar import is_empty_makeup
from app.crm.teachers import get_teachers

log = logging.getLogger(__name__)


@dataclass
class _LessonState:
    lessons: list[dict] = field(default_factory=list)
    active: bool = False


class LessonService:
    def __init__(self, browser: CrmBrowser) -> None:
        self.browser = browser
        self._states: dict[int, _LessonState] = {}

    def is_open(self, user_id: int) -> bool:
        state = self._states.get(user_id)
        return bool(state and state.active and self.browser.has_session(user_id))

    def drop(self, user_id: int) -> None:
        """Сбрасывает состояние урока при закрытии/истечении вкладки пользователя."""
        self._states.pop(user_id, None)

    # --- жизненный цикл ---------------------------------------------------
    def start(self, user_id: int) -> list[dict]:
        """Открывает календарь недели пользователя и возвращает занятия."""
        self._states.pop(user_id, None)  # без лишнего reset() прямо перед open_calendar()
        _, lessons = self.browser.open_calendar(user_id)
        ordered = sorted(
            (x for x in lessons if not is_empty_makeup(x)),
            key=lambda x: (x["date"], x["time"].zfill(13)),
        )
        self._states[user_id] = _LessonState(lessons=ordered, active=True)
        return ordered

    def open_lesson(self, user_id: int, index: int) -> dict:
        """Кликает по занятию, затем «Провести». Возвращает данные формы."""
        driver = self.browser.activate(user_id)
        state = self._states[user_id]
        lesson = state.lessons[index]
        get_teachers(driver, lesson)
        info = lesson_form.open_form(driver)
        info["title"] = f"{date.fromisoformat(lesson['date']):%d.%m} {lesson['time']}"
        return info

    def close(self, user_id: int) -> None:
        """Закрывает форму урока, оставляя сессию пользователя активной (таймер 40 мин)."""
        state = self._states.pop(user_id, None)
        if state and state.active:
            self.browser.reset(user_id)

    # --- заполнение формы -------------------------------------------------
    def student_present(self, user_id: int, customer_id, bonus=None) -> None:
        driver = self.browser.activate(user_id)
        lesson_form.set_present(driver, customer_id, True)
        if bonus:
            lesson_form.set_bonus(driver, customer_id, bonus)

    def student_absent(self, user_id: int, customer_id) -> None:
        driver = self.browser.activate(user_id)
        lesson_form.set_present(driver, customer_id, False)

    def student_reason(self, user_id: int, customer_id, excused: bool) -> None:
        driver = self.browser.activate(user_id)
        lesson_form.set_reason(driver, customer_id, excused)

    def student_note(self, user_id: int, customer_id, text) -> None:
        driver = self.browser.activate(user_id)
        lesson_form.set_note(driver, customer_id, text)

    def topic(self, user_id: int, text) -> None:
        driver = self.browser.activate(user_id)
        lesson_form.set_topic(driver, text)

    def homework(self, user_id: int, text) -> None:
        driver = self.browser.activate(user_id)
        lesson_form.set_homework(driver, text)

    def save(self, user_id: int) -> None:
        driver = self.browser.activate(user_id)
        lesson_form.save(driver)

    def open_lesson(self, user_id: int, index: int) -> dict:
        """Кликает по занятию, затем «Провести». Возвращает данные формы."""
        driver = self.browser.activate(user_id)
        state = self._states[user_id]
        lesson = state.lessons[index]
        get_teachers(driver, lesson)
        info = lesson_form.open_form(driver)
        info["title"] = f"{date.fromisoformat(lesson['date']):%d.%m} {lesson['time']}"
        info["lesson"] = dict(lesson)
        return info
