"""Заполнение и отправка формы «Провести» (анонс + данные урока) для отложенного и CLI-запуска."""
import logging
import re

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from app.config import get_settings
from app.crm import lesson_form
from app.crm.mouse import POLL
from app.crm.report import close_calendar_popover
from app.crm.teachers import click_event, visible_popovers

log = logging.getLogger(__name__)

GROUP_COUNT_RE = re.compile(r"\s*\(\s*\d+(?:\s*/\s*\d+)?\s*\)\s*$")

WAIT_POPOVER_BTN_JS = """
const btns = [...document.querySelectorAll('.popover button[data-url*="/lesson/update"]')];
return btns.some(b => b.getClientRects().length);
"""

READ_FORM_ERRORS_JS = """
const form = document.querySelector('.lesson-done-form');
if (!form) return [];
return [...form.querySelectorAll('.has-error .help-block, .help-block-error, .alert-danger')]
    .map(e => e.textContent.replace(/\\s+/g, ' ').trim())
    .filter(Boolean);
"""

FORM_CLOSED_JS = """
const form = document.querySelector('.lesson-done-form');
const busy = !!(window.jQuery && window.jQuery.active);
if (busy) return false;
return !form || !form.getClientRects().length;
"""


def _norm_group(name: str) -> str:
    return GROUP_COUNT_RE.sub("", " ".join((name or "").split())).strip().lower()


def find_matching_lesson(lessons: list[dict], target: dict) -> dict | None:
    """Находит запланированный урок на неделе, даже если изменился счётчик учеников в группе."""
    t_key = target.get("key")
    t_date = target.get("date")
    t_time = target.get("time")
    t_group = target.get("group") or ""
    t_norm_group = _norm_group(t_group)

    # 1. Точное совпадение (key + group)
    for item in lessons:
        if item.get("key") == t_key and item.get("group") == t_group:
            return item

    # 2. Совпадение даты, времени и названия группы без счётчика (8/10)
    for item in lessons:
        if (
            item.get("date") == t_date
            and item.get("time") == t_time
            and _norm_group(item.get("group") or "") == t_norm_group
        ):
            return item

    # 3. Совпадение key + дата + время
    for item in lessons:
        if item.get("key") == t_key and item.get("date") == t_date and item.get("time") == t_time:
            return item

    # 4. Единственный урок в эту дату и время с тем же предметом
    same_slot = [
        item for item in lessons
        if item.get("date") == t_date
        and item.get("time") == t_time
        and (item.get("subject") or "") == (target.get("subject") or "")
    ]
    if len(same_slot) == 1:
        return same_slot[0]
    return None


def _open_lesson_form(driver, lesson: dict) -> dict:
    """Кликает по карточке урока в календаре и открывает модалку «Провести»."""
    close_calendar_popover(driver)
    wait = WebDriverWait(driver, 10, poll_frequency=POLL)

    opened = False
    for _ in range(2):
        click_event(driver, lesson)
        try:
            wait.until(lambda d: d.execute_script(WAIT_POPOVER_BTN_JS))
            opened = True
            break
        except TimeoutException:
            if visible_popovers(driver):
                break

    if not opened:
        close_calendar_popover(driver)
        raise RuntimeError(
            "Кнопка «Провести» не найдена во всплывающем окне урока "
            "(возможно, урок уже проведён или отменён)."
        )

    return lesson_form.open_form(driver)


def _wait_form_saved(driver, timeout: int = 20) -> None:
    """Ждёт закрытия формы после клика «Сохранить» или читает ошибки валидации."""
    def done_or_error(d):
        if d.execute_script(FORM_CLOSED_JS):
            return ("ok", None)
        errors = d.execute_script(READ_FORM_ERRORS_JS)
        if errors:
            return ("error", "; ".join(dict.fromkeys(errors)))
        return False

    try:
        status, message = WebDriverWait(driver, timeout, poll_frequency=POLL).until(done_or_error)
    except TimeoutException:
        raise RuntimeError("Форма «Провести» не закрылась после нажатия «Сохранить».") from None

    if status == "error":
        raise RuntimeError(f"CRM отклонила сохранение формы: {message}")


def apply_lesson_payload(driver, lessons_on_week: list[dict], target_lesson: dict, payload: dict) -> dict:
    """Открывает форму «Провести», заполняет поля из payload и сохраняет при ALLOW_SAVE=1.

    Формат payload:
    {
        "homework": str,   # анонс / ДЗ
        "topic": str,      # тема занятия (опционально)
        "students": [      # опционально (заполняется при отложке из «Провести урок»)
            {
                "id": str,
                "name": str,
                "present": bool,
                "bonus": str | None,
                "excused": bool | None,
                "note": str | None,
            }
        ]
    }
    """
    matched = find_matching_lesson(lessons_on_week, target_lesson)
    if matched is None:
        raise RuntimeError(
            f"Урок {target_lesson.get('date')} {target_lesson.get('time')} "
            f"({target_lesson.get('group')}) не найден в календаре."
        )

    info = _open_lesson_form(driver, matched)
    warnings: list[str] = []

    homework = (payload.get("homework") or "").strip()
    if homework:
        lesson_form.set_homework(driver, homework)

    topic = (payload.get("topic") or "").strip()
    if topic:
        lesson_form.set_topic(driver, topic)

    existing_ids = {str(r["id"]) for r in info.get("rows", []) if r.get("writeoff")}
    for action in payload.get("students") or []:
        cid = str(action["id"])
        name = action.get("name") or cid
        if cid not in existing_ids:
            warnings.append(f"Ученик «{name}» не найден в списке списаний — пропущен")
            continue

        if action.get("present", True):
            lesson_form.set_present(driver, cid, True)
            bonus = action.get("bonus")
            if bonus:
                lesson_form.set_bonus(driver, cid, str(bonus))
            note = (action.get("note") or "").strip()
            if note:
                lesson_form.set_note(driver, cid, note)
        else:
            lesson_form.set_present(driver, cid, False)
            excused = action.get("excused")
            if excused is not None:
                lesson_form.set_reason(driver, cid, bool(excused))

    if get_settings().allow_save:
        lesson_form.save(driver)
        _wait_form_saved(driver)
        return {"saved": True, "warnings": warnings, "info": info, "lesson": matched}

    return {"saved": False, "warnings": warnings, "info": info, "lesson": matched}
