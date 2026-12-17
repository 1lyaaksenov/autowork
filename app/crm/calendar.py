"""Календарь: переход в «Уроки», режим «Неделя», быстрая навигация по датам и разбор занятий."""
import re
import time
from datetime import date

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from app.crm.mouse import POLL, fast_click
from app.crm.teachers import split_teachers

# подходит любой номер после /teacher/ и как короткий, так и полный адрес
LESSONS_LINK = (By.CSS_SELECTOR, 'a[href*="/teacher/"][href*="/calendar/index"]')
WEEK_BUTTON = (By.CSS_SELECTOR, "button.fc-agendaWeek-button")
PREV_BUTTON = (By.CSS_SELECTOR, "button.fc-prev-button")
NEXT_BUTTON = (By.CSS_SELECTOR, "button.fc-next-button")
# счётчик учеников в конце названия равен нулю: (0), (0/0)
EMPTY_GROUP = re.compile(r"\(\s*0(\s*/\s*\d+)*\s*\)\s*$")
WEEKDAYS = ["Понедельник", "Вторник", "Среда", "Четверг",
            "Пятница", "Суббота", "Воскресенье"]
WEEKDAYS_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
STABLE_SECONDS = 0.2  # пауза стабильности после завершения AJAX

# Дата занятия определяется по номеру колонки, в которой оно стоит
PARSE_JS = """
const view = document.querySelector('.fc-agendaWeek-view');
const dates = [...view.querySelectorAll('th.fc-day-header')].map(th => th.dataset.date);
const columns = view.querySelectorAll(
    '.fc-content-skeleton > table > tbody > tr > td:not(.fc-axis)');
const clean = s => s.replace(/\\s+/g, ' ').trim();
const lessons = [];

columns.forEach((column, i) => {
    column.querySelectorAll('a.fc-time-grid-event').forEach(event => {
        const time = event.querySelector('.fc-time');
        const title = event.querySelector('.fc-title');

        // текст названия разделён иконками: предмет, группа, преподаватель
        const parts = [''];
        title.childNodes.forEach(node => {
            if (node.nodeName === 'I') parts.push('');
            else parts[parts.length - 1] += node.textContent;
        });
        const filled = parts.map(clean).filter(Boolean);

        const place = [...time.childNodes]
            .filter(node => node.nodeType === Node.TEXT_NODE)
            .map(node => node.textContent).join(' ');

        lessons.push({
            key: event.getAttribute('room_time'),
            date: dates[i],
            time: time.dataset.full,
            subject: filled[0] || '',
            group: filled[1] || '',
            place: clean(place).replace(/^Локация /, '')
        });
    });
});
return lessons;
"""

GOTO_DATE_JS = """
const view = document.querySelector('.fc-agendaWeek-view');
const fc = view && view.closest('.fc');
if (fc && window.jQuery && typeof window.jQuery(fc).fullCalendar === 'function') {
    window.jQuery(fc).fullCalendar('gotoDate', arguments[0]);
    return true;
}
return false;
"""


def wait_calendar_loaded(driver, wait):
    """Ждёт, пока неделя отрисуется и AJAX-запросы завершатся."""
    wait.until(lambda d: d.find_elements(By.CSS_SELECTOR, ".fc-agendaWeek-view"))
    previous = None
    stable_since = time.monotonic()

    def is_stable(d):
        nonlocal previous, stable_since
        current, busy = d.execute_script(
            "return [[...document.querySelectorAll('a.fc-time-grid-event')]"
            ".map(e => e.textContent).join('|'),"
            "!!(window.jQuery && window.jQuery.active)];"
        )
        if busy or current != previous:
            previous = current
            stable_since = time.monotonic()
            return False
        return time.monotonic() - stable_since >= STABLE_SECONDS

    wait.until(is_stable)


def open_lessons(driver):
    """Переходит сразу по адресу раздела «Уроки» без кликов по меню."""
    wait = WebDriverWait(driver, 15, poll_frequency=POLL)
    try:
        links = wait.until(lambda d: d.find_elements(*LESSONS_LINK))
    except TimeoutException:
        found = sorted({
            a.get_attribute("href")
            for a in driver.find_elements(By.CSS_SELECTOR, "a[href]")
        })
        raise RuntimeError(
            f"Ссылка «Уроки» не найдена.\nСтраница: {driver.current_url}\n"
            "Ссылки на странице:\n" + "\n".join(found)
        ) from None

    href = links[0].get_attribute("href")
    if href:
        driver.get(href)
    else:
        fast_click(driver, wait, links[0])


def ensure_week_view(driver, wait=None):
    """Мгновенно переключает календарь в режим «Неделя», если он ещё не активен."""
    wait = wait or WebDriverWait(driver, 30, poll_frequency=POLL)
    button = wait.until(lambda d: d.find_element(*WEEK_BUTTON))
    if "fc-state-active" not in (button.get_attribute("class") or ""):
        fast_click(driver, wait, button)


def get_week(driver):
    """Читает занятия открытой недели."""
    wait_calendar_loaded(driver, WebDriverWait(driver, 30, poll_frequency=POLL))
    return driver.execute_script(PARSE_JS)


def week_dates(driver):
    """Даты колонок открытой недели в формате ГГГГ-ММ-ДД."""
    return driver.execute_script(
        "return [...document.querySelectorAll("
        "'.fc-agendaWeek-view th.fc-day-header')].map(th => th.dataset.date);"
    )


def goto_date(driver, target: date) -> bool:
    """Мгновенно переходит на неделю с указанной датой через API FullCalendar."""
    iso = target.isoformat()
    dates = week_dates(driver)
    if dates and dates[0] == iso:
        return True
    if not driver.execute_script(GOTO_DATE_JS, iso):
        return False
    try:
        WebDriverWait(driver, 10, poll_frequency=POLL).until(
            lambda d: (cur := week_dates(d)) and cur[0] == iso
        )
        return True
    except TimeoutException:
        return False


def switch_week(driver, button, parse: bool = True):
    """Мгновенно кликает стрелку через JS, ждёт смены дат и (если нужно) читает неделю."""
    wait = WebDriverWait(driver, 30, poll_frequency=POLL)
    before = week_dates(driver)
    fast_click(driver, wait, button)
    wait.until(lambda d: week_dates(d) not in ([], before))
    return get_week(driver) if parse else None


def next_week(driver, parse: bool = True):
    return switch_week(driver, NEXT_BUTTON, parse=parse)


def prev_week(driver, parse: bool = True):
    return switch_week(driver, PREV_BUTTON, parse=parse)


def get_schedule(driver):
    """Открывает «Уроки» в режиме недели и читает текущую неделю."""
    open_lessons(driver)
    ensure_week_view(driver)
    return get_week(driver)


def is_makeup(lesson) -> bool:
    """Любая отработка (используется для исключения из отчёта)."""
    subject = (lesson.get("subject") or "").lower()
    group = (lesson.get("group") or "").lower()
    return "отработка" in subject or "отработка" in group


def is_empty_makeup(lesson):
    """Отработка, на которую никто не записан."""
    return lesson["subject"] == "Отработка" and bool(EMPTY_GROUP.search(lesson["group"]))


def format_schedule(lessons, role: str | None = None):
    lessons = [x for x in lessons if not is_empty_makeup(x)]
    if not lessons:
        return "На этой неделе занятий не найдено"

    show_tutors = role != "tutor"
    show_assistants = role != "assistant"

    by_day: dict[str, list[dict]] = {}
    for lesson in sorted(lessons, key=lambda x: (x["date"], x["time"].zfill(13))):
        by_day.setdefault(lesson["date"], []).append(lesson)

    lines = []
    for day_iso, day_lessons in by_day.items():
        day = date.fromisoformat(day_iso)
        lines.append(f"\n{WEEKDAYS[day.weekday()]}, {day:%d.%m}")

        parsed_staff = [split_teachers(lesson.get("teachers") or []) for lesson in day_lessons]
        tutor_sets = [frozenset(tutors) for tutors, _ in parsed_staff]
        assistant_sets = [frozenset(assistants) for _, assistants in parsed_staff]

        # Не выводим ни преподавателя, ни ассистента, если он повторяется на всех уроках дня
        hide_tutors = len(day_lessons) > 1 and bool(tutor_sets[0]) and len(set(tutor_sets)) == 1
        hide_assistants = len(day_lessons) > 1 and bool(assistant_sets[0]) and len(set(assistant_sets)) == 1

        for lesson, (tutors, assistants) in zip(day_lessons, parsed_staff):
            lines.append(f"{lesson['time']}  {lesson['subject']}: {lesson['group']}")
            staff_parts = []
            if show_tutors and tutors and not hide_tutors:
                label = "Преподаватели" if len(tutors) > 1 else "Преподаватель"
                staff_parts.append(f"{label}: {', '.join(tutors)}")
            if show_assistants and assistants and not hide_assistants:
                label = "Ассистенты" if len(assistants) > 1 else "Ассистент"
                staff_parts.append(f"{label}: {', '.join(assistants)}")
            if staff_parts:
                lines.append("  " + " | ".join(staff_parts))

    return "\n".join(lines).strip()
