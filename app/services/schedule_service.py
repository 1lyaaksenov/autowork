"""Получение расписания через изолированную вкладку пользователя (CrmBrowser)."""
import logging
from datetime import date, datetime, timedelta

from app.config import get_settings
from app.crm.browser import CrmBrowser
from app.crm.calendar import WEEKDAYS, get_week, goto_date, is_empty_makeup, next_week, prev_week, week_dates
from app.crm.report import close_calendar_popover
from app.crm.teachers import get_teachers, split_teachers

TIMEZONE = get_settings().timezone
SEARCH_WEEKS = 8  # на сколько недель вперёд искать занятия


def today():
    return datetime.now(TIMEZONE).date()


def monday_of(day):
    return day - timedelta(days=day.weekday())


def go_to_week(driver, lessons, monday):
    """Мгновенно переходит на неделю с указанным понедельником (через gotoDate или JS-клик)."""
    current = week_dates(driver)
    if current and date.fromisoformat(current[0]) == monday:
        return get_week(driver) if lessons is None else lessons

    if goto_date(driver, monday):
        return get_week(driver)

    while (shown := date.fromisoformat(week_dates(driver)[0])) != monday:
        step = next_week if shown < monday else prev_week
        step(driver, parse=False)
    return get_week(driver)


def is_upcoming(lesson, now):
    """Занятие ещё не закончилось."""
    end = lesson["time"].split("-")[-1].strip()
    finish = datetime.strptime(f"{lesson['date']} {end}", "%Y-%m-%d %H:%M")
    return finish.replace(tzinfo=TIMEZONE) > now


def pick_next(lessons, now):
    """Первое из предстоящих занятий (пустые отработки не считаются)."""
    upcoming = [
        x for x in lessons
        if not is_empty_makeup(x) and is_upcoming(x, now)
    ]
    return min(upcoming, key=lambda x: (x["date"], x["time"].zfill(13)), default=None)


def search_upcoming(driver, lessons):
    """Ищет первую неделю с предстоящим занятием: (понедельник, занятия, занятие)."""
    start = monday_of(today())
    for offset in range(SEARCH_WEEKS):
        monday = start + timedelta(weeks=offset)
        lessons = go_to_week(driver, lessons, monday)
        lesson = pick_next(lessons, datetime.now(TIMEZONE))
        if lesson:
            return monday, lessons, lesson
    return None


def _attach_teachers(driver, lessons: list[dict]) -> None:
    """Читает преподавателей и ассистентов для каждого занятия недели."""
    for lesson in lessons:
        if is_empty_makeup(lesson):
            continue
        try:
            close_calendar_popover(driver)
            lesson["teachers"] = get_teachers(driver, lesson)
        except Exception:
            logging.warning(
                "Не удалось получить преподавателей для %s %s",
                lesson.get("date"),
                lesson.get("time"),
            )
            lesson["teachers"] = []
    close_calendar_popover(driver)


def fetch_next_lesson(browser: CrmBrowser, user_id: int, role: str | None = None) -> str:
    driver, lessons = browser.open_calendar(user_id)
    found = search_upcoming(driver, lessons)
    if not found:
        return f"В ближайшие {SEARCH_WEEKS} недель занятий не найдено"
    lesson = found[2]
    show_tutors = role != "tutor"
    show_assistants = role != "assistant"
    try:
        close_calendar_popover(driver)
        teachers = get_teachers(driver, lesson)
        close_calendar_popover(driver)
        tutors, assistants = split_teachers(teachers)
        staff_lines = []
        if show_tutors:
            if tutors:
                label = "Преподаватели" if len(tutors) > 1 else "Преподаватель"
                staff_lines.append(f"{label}: {', '.join(tutors)}")
            else:
                staff_lines.append("Преподаватель: не указан")
        if show_assistants:
            if assistants:
                label = "Ассистенты" if len(assistants) > 1 else "Ассистент"
                staff_lines.append(f"{label}: {', '.join(assistants)}")
            else:
                staff_lines.append("Ассистент: не указан")
        staff_text = "\n".join(staff_lines)
    except Exception:
        # расписание покажем, даже если окно с преподавателями не открылось
        logging.exception("Не удалось получить преподавателей")
        staff_text = (
            "Ассистент: не удалось получить"
            if role == "tutor"
            else "Преподаватель: не удалось получить"
        )
    day = date.fromisoformat(lesson["date"])
    return (
        f"Ближайший урок\n\n{WEEKDAYS[day.weekday()]}, {day:%d.%m}\n"
        f"{lesson['time']}  {lesson['subject']}: {lesson['group']}\n\n"
        f"{staff_text}"
    )


def fetch_week(browser: CrmBrowser, user_id: int, monday=None, include_teachers: bool = False):
    """Неделя с указанной даты, а без неё - ближайшая с предстоящими занятиями.

    Возвращает (понедельник, список занятий).
    """
    driver, lessons = browser.open_calendar(user_id, reuse_current=monday is not None)
    if monday is None:
        found = search_upcoming(driver, lessons)
        if found:
            monday, lessons = found[0], found[1]
        else:
            monday = monday_of(today())
            lessons = go_to_week(driver, lessons, monday)
    else:
        lessons = go_to_week(driver, lessons, monday)

    if include_teachers:
        _attach_teachers(driver, lessons)
    return monday, lessons
