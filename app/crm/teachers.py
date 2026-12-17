"""Преподаватели занятия из всплывающего окна в календаре (мгновенный JS-клик без мыши)."""
import re

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.support.ui import WebDriverWait

from app.crm.mouse import POLL

TUTOR_PREFIX_RE = re.compile(r"^(?:[тТ]ьютор[\s:.-]+|[тТ]\.\s*|[тТ]\s+|[тТ]-(?=\S)|т(?=[А-ЯЁA-Z]))")
ASSISTANT_PREFIX_RE = re.compile(
    r"^(?:[аА]ссистент[\s:.-]+|[аАaA]\.\s*|[аАaA]\s+|[аАaA]-(?=\S)|а(?=[А-ЯЁA-Z]))"
)

FIND_EVENT_JS = """
const [key, group] = arguments;
for (const el of document.querySelectorAll(`a.fc-time-grid-event[room_time="${CSS.escape(key)}"]`)) {
    const text = el.textContent.replace(/\\s+/g, ' ').trim();
    if (text.includes(group)) return el;
}
return null;
"""

CLICK_EVENT_JS = """
const [key, group] = arguments;
for (const el of document.querySelectorAll(`a.fc-time-grid-event[room_time="${CSS.escape(key)}"]`)) {
    const text = el.textContent.replace(/\\s+/g, ' ').trim();
    if (text.includes(group)) {
        el.click();
        return true;
    }
}
return false;
"""

TEACHERS_JS = """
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
        return {time: noZero(clean(fields['Время'] || '')), teachers};
    });

const exact = parsed.find(p => p.time.startsWith(wanted));
if (exact) return exact.teachers;
return parsed.length === 1 ? parsed[0].teachers : null;
"""


def _short_name(full_name: str) -> str:
    """Оставляет фамилию и имя (первые два слова), убирая отчество."""
    return " ".join(full_name.split()[:2])


def split_teachers(teachers: list[str]) -> tuple[list[str], list[str]]:
    """Делит список из поля «Педагог(и)» на (преподаватели, ассистенты) без префиксов и отчеств."""
    tutors: list[str] = []
    assistants: list[str] = []
    for raw in teachers:
        cleaned = " ".join((raw or "").split())
        if not cleaned:
            continue
        if ASSISTANT_PREFIX_RE.match(cleaned):
            name = _short_name(ASSISTANT_PREFIX_RE.sub("", cleaned, count=1).strip())
            if name and name not in assistants:
                assistants.append(name)
        elif TUTOR_PREFIX_RE.match(cleaned):
            name = _short_name(TUTOR_PREFIX_RE.sub("", cleaned, count=1).strip())
            if name and name not in tutors:
                tutors.append(name)
        else:
            name = _short_name(cleaned)
            if name and name not in tutors:
                tutors.append(name)
    return tutors, assistants


def find_event(driver, lesson):
    """Находит на открытой неделе блок нужного занятия."""
    event = driver.execute_script(FIND_EVENT_JS, lesson["key"], lesson["group"])
    if event is not None:
        return event
    raise RuntimeError("Блок занятия не найден в календаре")


def click_event(driver, lesson) -> None:
    """Находит блок занятия и мгновенно кликает по нему за один вызов JS."""
    if not driver.execute_script(CLICK_EVENT_JS, lesson["key"], lesson["group"]):
        raise RuntimeError("Блок занятия не найден в календаре")


def visible_popovers(driver):
    return driver.execute_script(
        "return [...document.querySelectorAll('.popover')]"
        ".filter(p => p.getClientRects().length).length;"
    )


def get_teachers(driver, lesson):
    """Открывает окно занятия через JS-клик и возвращает список преподавателей."""
    start, end = (part.strip() for part in lesson["time"].split("-"))

    def read_popover(d):
        teachers = d.execute_script(TEACHERS_JS, start, end)
        return False if teachers is None else (teachers,)

    popover_wait = WebDriverWait(driver, 10, poll_frequency=POLL)
    for _ in range(2):
        click_event(driver, lesson)
        try:
            return popover_wait.until(read_popover)[0]
        except TimeoutException:
            if visible_popovers(driver):
                break
    shown = driver.execute_script(
        "return [...document.querySelectorAll('.popover')].map(p => "
        "p.getClientRects().length + ': ' + p.textContent.replace(/\\s+/g, ' ').slice(0, 150));"
    )
    raise RuntimeError(f"Окно занятия {start}-{end} не открылось. Окон на странице: {shown}")
