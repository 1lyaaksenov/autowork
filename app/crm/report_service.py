"""Сбор уроков прошлой недели (без отработок) для генерации отчёта."""
import logging
from datetime import date, timedelta

from app.crm.browser import CrmBrowser
from app.crm.calendar import WEEKDAYS_SHORT, is_makeup
from app.crm.report import read_lesson_details
from app.services.schedule_service import go_to_week, monday_of, today

log = logging.getLogger(__name__)


def fetch_previous_week_report_items(browser: CrmBrowser, user_id: int) -> tuple[date, list[dict]]:
    """Переходит на прошлую неделю и по одному собирает данные по всем урокам (кроме отработок)."""
    prev_monday = monday_of(today()) - timedelta(weeks=1)
    driver, lessons = browser.open_calendar(user_id, reuse_current=True)
    lessons = go_to_week(driver, lessons, prev_monday)

    regular = sorted(
        (x for x in lessons if not is_makeup(x)),
        key=lambda x: (x["date"], x["time"].zfill(13)),
    )

    items: list[dict] = []
    for lesson in regular:
        day = date.fromisoformat(lesson["date"])
        start_time = lesson["time"].split("-")[0].strip()
        group_label = f"{WEEKDAYS_SHORT[day.weekday()]} {start_time}"
        try:
            details = read_lesson_details(driver, lesson)
        except Exception:
            log.exception("Не удалось прочитать окно урока %s %s", lesson["date"], lesson["time"])
            details = {
                "teacher": "не удалось получить",
                "assistant": "не удалось получить",
                "location": lesson.get("place") or "не указана",
                "module": lesson.get("subject") or "не указан",
                "attendance": "— / —",
                "absent_students": [],
                "lesson_comment": "",
            }
        items.append({
            "date": lesson["date"],
            "time": lesson["time"],
            "group": group_label,
            "teacher": details["teacher"],
            "assistant": details["assistant"],
            "location": details["location"],
            "module": details["module"],
            "attendance": details["attendance"],
            "absent_students": details["absent_students"],
            "lesson_comment": details["lesson_comment"],
        })
    return prev_monday, items
