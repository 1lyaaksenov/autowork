"""Преподаватели занятия из всплывающего окна в календаре.

Мышь нажимает только на блок занятия. Кнопки внутри окна
(«Провести», «Отменить») скрипт не трогает.
"""
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.support.ui import WebDriverWait

from app.crm.mouse import POLL, move_and_click

FIND_EVENT_JS = """
const [key, group] = arguments;
for (const el of document.querySelectorAll(`a.fc-time-grid-event[room_time="${CSS.escape(key)}"]`)) {
    const text = el.textContent.replace(/\\s+/g, ' ').trim();
    if (text.includes(group)) return el;
}
return null;
"""

# Читает видимое окно занятия. Берёт окно с нужным временем, а если такого нет,
# но на странице ровно одно окно - то его (его мы только что открыли кликом).
TEACHERS_JS = """
const [start, end] = arguments;
const clean = s => s.replace(/\\s+/g, ' ').trim();
const noZero = s => s.replace(/\\b0(?=\\d:)/g, '');
const wanted = noZero(`с ${start} до ${end}`);

const parsed = [...document.querySelectorAll('.popover')]
    .filter(p => p.getClientRects().length)  // скрытые окна пропускаем
    .map(p => {
        const fields = {};
        p.querySelectorAll('dl').forEach(dl => {
            const name = dl.querySelector('dt');
            const value = dl.querySelector('dd');
            if (name && value) fields[clean(name.textContent)] = value.textContent;
        });
        // имена в окне разделены переносами или длинными пробелами
        const teachers = (fields['Педагог(и)'] || '').split(/\\n|\\s{2,}/).map(clean).filter(Boolean);
        return {time: noZero(clean(fields['Время'] || '')), teachers};
    });

const exact = parsed.find(p => p.time.startsWith(wanted));
if (exact) return exact.teachers;
return parsed.length === 1 ? parsed[0].teachers : null;
"""


def find_event(driver, lesson):
    """Находит на открытой неделе блок нужного занятия."""
    event = driver.execute_script(FIND_EVENT_JS, lesson["key"], lesson["group"])
    if event is not None:
        return event
    raise RuntimeError("Блок занятия не найден в календаре")


def visible_popovers(driver):
    return driver.execute_script(
        "return [...document.querySelectorAll('.popover')]"
        ".filter(p => p.getClientRects().length).length;"
    )


def get_teachers(driver, lesson):
    """Кликает мышкой по занятию и возвращает преподавателей из открывшегося окна.

    Окно закрывается кликом в любое место вне его, поэтому мышь нажимает
    только на блок занятия. Повторный клик делается лишь если окна нет совсем.
    """
    start, end = (part.strip() for part in lesson["time"].split("-"))

    def read_popover(d):
        teachers = d.execute_script(TEACHERS_JS, start, end)
        # False заставляет ждать дальше; пустой список означает «не указаны»
        return False if teachers is None else (teachers,)

    event = find_event(driver, lesson)
    click_wait = WebDriverWait(driver, 15, poll_frequency=POLL)
    popover_wait = WebDriverWait(driver, 10, poll_frequency=POLL)
    for _ in range(2):
        move_and_click(driver, click_wait, event)
        try:
            return popover_wait.until(read_popover)[0]
        except TimeoutException:
            if visible_popovers(driver):
                break  # окно есть, но это не то: повторный клик его закроет
    shown = driver.execute_script(
        "return [...document.querySelectorAll('.popover')].map(p => "
        "p.getClientRects().length + ': ' + p.textContent.replace(/\\s+/g, ' ').slice(0, 150));"
    )
    raise RuntimeError(f"Окно занятия {start}-{end} не открылось. Окон на странице: {shown}")
