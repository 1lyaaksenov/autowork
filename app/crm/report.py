"""Чтение данных урока из всплывающего окна календаря для генерации отчёта.

Все нажатия (открытие урока, закрытие окна, при необходимости чтение посещаемости)
выполняются мышью через move_and_click.
"""
import logging
import re

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from app.crm.mouse import POLL, move_and_click
from app.crm.teachers import find_event, visible_popovers

log = logging.getLogger(__name__)

# Счётчик детей в названии группы на карточке: (8/10), (3/3) или (10)
COUNT_PAIR_RE = re.compile(r"\(\s*(\d+)\s*/\s*(\d+)\s*\)")
COUNT_SINGLE_RE = re.compile(r"\(\s*(\d+)\s*\)\s*$")
# Префикс тьютора перед именем: «т Аксенов Илья», «Т. Аксенов Илья», «тАксенов Илья»
TUTOR_PREFIX_RE = re.compile(r"^(?:[тТ]ьютор[\s:.-]+|[тТ]\.\s*|[тТ]\s+|[тТ]-(?=\S)|т(?=[А-ЯЁA-Z]))")

POPOVER_REPORT_JS = """
const [start, end] = arguments;
const clean = s => s.replace(/\\s+/g, ' ').trim();
const noZero = s => s.replace(/\\b0(?=\\d:)/g, '');
const wanted = noZero(`с ${start} до ${end}`);

const parsed = [...document.querySelectorAll('.popover')]
    .filter(p => p.getClientRects().length)
    .map(p => {
        const fields = {};
        p.querySelectorAll('dl').forEach(dl => {
            const name = dl.querySelector('dt');
            const value = dl.querySelector('dd');
            if (name && value) fields[clean(name.textContent)] = value.textContent;
        });

        const teachers = (fields['Педагог(и)'] || '')
            .split(/\\n|\\s{2,}|,|;/)
            .map(clean)
            .filter(Boolean);

        let topic = '';
        let location = '';
        let attendanceText = '';
        for (const [key, val] of Object.entries(fields)) {
            const k = key.toLowerCase();
            if (!topic && (k.startsWith('тема') || k.startsWith('модуль')))
                topic = clean(val);
            if (!location && (k.startsWith('локац') || k.startsWith('аудитор')))
                location = clean(val).replace(/^Локация\\s+/i, '');
            if (!attendanceText && (k.startsWith('клиент') || k.startsWith('ученик') || k.startsWith('посещ')))
                attendanceText = clean(val);
        }

        const hasUpdateBtn = !!p.querySelector('[data-url*="/lesson/update"]');
        return {
            time: noZero(clean(fields['Время'] || '')),
            teachers,
            topic,
            location,
            attendanceText,
            hasUpdateBtn,
        };
    });

const exact = parsed.find(p => p.time.startsWith(wanted));
if (exact) return exact;
return parsed.length === 1 ? parsed[0] : null;
"""

MODAL_ATTENDANCE_JS = """
const rows = [...document.querySelectorAll('.modal.in tr.details-item, .lesson-done-form tr.details-item')];
if (!rows.length) return null;
let present = 0;
let total = 0;
for (const tr of rows) {
    const attend = tr.querySelector('.details-attend');
    if (attend) {
        total += 1;
        if (attend.checked) present += 1;
    } else if (tr.querySelector('.customer-name')) {
        total += 1;
    }
}
return total ? {present, total} : null;
"""


def _without_patronymic(full_name: str) -> str:
    """Оставляет только фамилию и имя (первые два слова), убирая отчество."""
    parts = full_name.split()
    return " ".join(parts[:2])


def pick_tutor(teachers: list[str]) -> str:
    """Выбирает педагога с префиксом «т» перед именем, убирает префикс и отчество."""
    for raw in teachers:
        cleaned = " ".join(raw.split())
        if TUTOR_PREFIX_RE.match(cleaned):
            name = TUTOR_PREFIX_RE.sub("", cleaned, count=1).strip()
            if name:
                return _without_patronymic(name)
    cleaned_all = [_without_patronym(t) for t in teachers if t.strip()]
    return ", ".join(cleaned_all) if cleaned_all else "не указан"



def parse_attendance_from_text(text: str) -> str | None:
    match = COUNT_PAIR_RE.search(text or "")
    if match:
        return f"{match.group(1)} / {match.group(2)}"
    return None


def close_calendar_popover(driver) -> None:
    """Закрывает открытое окно урока в календаре мышью."""
    if not visible_popovers(driver):
        return
    wait = WebDriverWait(driver, 5, poll_frequency=POLL)
    close_buttons = [
        b for b in driver.find_elements(
            By.CSS_SELECTOR,
            ".popover .popover-title a, .popover .popover-title .close, .popover .close",
        )
        if b.is_displayed()
    ]
    if close_buttons:
        try:
            move_and_click(driver, wait, close_buttons[0])
        except Exception:
            pass
    else:
        # Если крестика нет — кликаем мышью в безопасную шапку календаря вне поповера
        anchors = [
            el for el in driver.find_elements(By.CSS_SELECTOR, ".fc-center h2, th.fc-axis")
            if el.is_displayed()
        ]
        if anchors:
            try:
                move_and_click(driver, wait, anchors[0])
            except Exception:
                pass
    try:
        wait.until(lambda d: visible_popovers(d) == 0)
    except TimeoutException:
        driver.execute_script("if (window.calendar_popover_close) calendar_popover_close();")


def _read_attendance_from_modal(driver) -> str | None:
    """Запасной способ: открывает окно урока мышью, считает посещаемость и закрывает его."""
    wait = WebDriverWait(driver, 10, poll_frequency=POLL)
    buttons = [
        b for b in driver.find_elements(By.CSS_SELECTOR, '.popover [data-url*="/lesson/update"]')
        if b.is_displayed()
    ]
    if not buttons:
        return None
    try:
        move_and_click(driver, wait, buttons[0])
        wait.until(lambda d: d.find_elements(By.CSS_SELECTOR, ".modal.in tr.details-item, .lesson-done-form tr.details-item"))
        counts = driver.execute_script(MODAL_ATTENDANCE_JS)
        return f"{counts['present']} / {counts['total']}" if counts else None
    except Exception:
        log.debug("Не удалось прочитать посещаемость из модального окна", exc_info=True)
        return None
    finally:
        close_btns = [
            b for b in driver.find_elements(By.CSS_SELECTOR, ".modal.in .close, .modal.in [data-dismiss='modal']")
            if b.is_displayed()
        ]
        if close_btns:
            try:
                move_and_click(driver, WebDriverWait(driver, 5, poll_frequency=POLL), close_btns[0])
                WebDriverWait(driver, 5, poll_frequency=POLL).until(
                    lambda d: not any(m.is_displayed() for m in d.find_elements(By.CSS_SELECTOR, ".modal.in"))
                )
            except Exception:
                driver.execute_script("if (window.jQuery) jQuery('.modal.in').modal('hide');")


def read_lesson_details(driver, lesson: dict) -> dict:
    """Кликает мышью по занятию и извлекает педагога, тему, локацию и количество детей."""
    close_calendar_popover(driver)
    start, end = (part.strip() for part in lesson["time"].split("-"))
    event = find_event(driver, lesson)
    click_wait = WebDriverWait(driver, 15, poll_frequency=POLL)
    popover_wait = WebDriverWait(driver, 10, poll_frequency=POLL)

    info = None
    for _ in range(2):
        move_and_click(driver, click_wait, event)
        try:
            info = popover_wait.until(lambda d: d.execute_script(POPOVER_REPORT_JS, start, end))
            break
        except TimeoutException:
            if visible_popovers(driver):
                break

    if info is None:
        close_calendar_popover(driver)
        raise RuntimeError(f"Окно занятия {lesson['date']} {lesson['time']} не открылось")

    attendance = (
        parse_attendance_from_text(lesson.get("group", ""))
        or parse_attendance_from_text(info.get("attendanceText", ""))
    )
    if not attendance and info.get("hasUpdateBtn"):
        attendance = _read_attendance_from_modal(driver)
    if not attendance:
        single = COUNT_SINGLE_RE.search(lesson.get("group", ""))
        attendance = f"{single.group(1)} / {single.group(1)}" if single else "— / —"

    close_calendar_popover(driver)
    return {
        "teacher": pick_tutor(info.get("teachers") or []),
        "location": (lesson.get("place") or info.get("location") or "не указана").strip(),
        "module": (info.get("topic") or lesson.get("subject") or "не указан").strip(),
        "attendance": attendance,
    }
