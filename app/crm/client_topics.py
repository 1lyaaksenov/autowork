"""Темы уроков клиента от первого занятия до сегодняшнего дня -> txt-файл.

Запуск:  python -m app.crm.client_topics 8608
    или  python -m app.crm.client_topics https://kiberonevladimir.s20.online/teacher/5/customer/view?id=8608

Мышь по очереди кликает по дате каждого урока в блоке занятий клиента, скрипт читает «Тему»
из всплывающего окна. Если темы нет, в файл пишется только дата. Кнопки внутри окна
(«Открыть», «Провести», «Вернуть») не нажимаются, на сайте ничего не меняется.
"""
import re
import sys
from datetime import date, datetime

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from app.config import get_settings
from app.crm.auth import LoginRequired, load_cookies, open_with_cookies, save_cookies
from app.crm.driver import create_driver
from app.crm.mouse import move_and_click

# быстрые движения мыши (по умолчанию в проекте 800 мс + пауза 0.3 с на каждое нажатие)
FAST = {"duration": 60, "pause": 0.02}
POLL = 0.1  # как часто проверять, появилось ли окно

NO_TOPIC = "(темы нет)"
NOT_OPENED = "(окно урока не открылось)"

# Уроки в блоке клиента: id, дата и статус (1 - запланирован, 2 - отменён, 3 - проведён)
FIELDS_JS = """
return [...document.querySelectorAll('.bob-field')].map(el => ({
    id: el.dataset.id, date: el.dataset.date, status: el.dataset.s
}));
"""

# У части уроков окно уже лежит в атрибуте data-content значка: тему можно прочитать
# без клика. Для остальных сайт подгружает окно только после клика.
ATTR_TOPIC_JS = """
const icon = document.querySelector(`.bob-field[data-id="${arguments[0]}"] .popover-container`);
const html = icon && icon.getAttribute('data-content');
if (!html) return null;
const doc = new DOMParser().parseFromString(html, 'text/html');
let topic = '';
doc.querySelectorAll('dl').forEach(dl => {
    const name = dl.querySelector('dt'), value = dl.querySelector('dd');
    if (name && value && name.textContent.trim().startsWith('Тема'))
        topic = value.textContent.replace(/\\s+/g, ' ').trim();
});
return {topic: topic};
"""

# Тема из окна этого урока. Окно узнаётся по кнопке «Открыть»: в ней адрес
# .../lesson/update?id=<номер урока>, он совпадает с data-id блока в календаре клиента.
TOPIC_JS = """
const id = arguments[0];
const isMine = e => {
    const url = e.getAttribute('data-url') || '';
    return url.includes('lesson/update?id=' + id + '&') || url.endsWith('lesson/update?id=' + id);
};
for (const popover of document.querySelectorAll('.popover')) {
    if (!popover.getClientRects().length) continue;  // скрытые окна пропускаем
    if (![...popover.querySelectorAll('[data-url]')].some(isMine)) continue;
    let topic = '';
    popover.querySelectorAll('dl').forEach(dl => {
        const name = dl.querySelector('dt'), value = dl.querySelector('dd');
        if (name && value && name.textContent.trim().startsWith('Тема'))
            topic = value.textContent.replace(/\\s+/g, ' ').trim();
    });
    return {topic: topic};
}
return null;
"""


def customer_url(arg: str) -> str:
    if arg.startswith("http"):
        return arg
    return f"{get_settings().base_url.rstrip('/')}/teacher/5/customer/view?id={arg}"


def customer_id(url: str) -> str:
    match = re.search(r"id=(\d+)", url)
    return match.group(1) if match else "client"


def dump_page(driver, url: str) -> str:
    """Сохраняет страницу и скриншот для разбора, возвращает описание того, что на странице."""
    name = customer_id(url)
    (get_settings().data_dir / f"debug_{name}.html").write_text(driver.page_source, encoding="utf-8")
    driver.save_screenshot(str(get_settings().data_dir / f"debug_{name}.png"))
    tabs = driver.execute_script(
        "return [...document.querySelectorAll('.nav-tabs a, .nav-tabs li')]"
        ".map(e => e.textContent.replace(/\\s+/g, ' ').trim()).filter(Boolean).slice(0, 15);"
    )
    return (f"Адрес: {driver.current_url}\nЗаголовок: {driver.title}\n"
            f"Вкладки на странице: {tabs}\n"
            f"Сохранено: debug_{name}.html и debug_{name}.png (в папке проекта)")


def open_customer(driver, url: str) -> None:
    cookies = load_cookies()
    if not cookies or not open_with_cookies(driver, cookies):
        raise LoginRequired
    save_cookies(driver)
    driver.get(url)
    try:
        WebDriverWait(driver, 30, poll_frequency=POLL).until(
            lambda d: d.find_elements(By.CSS_SELECTOR, ".bob-field") or d.find_elements(By.ID, "loginform-username")
        )
    except TimeoutException:
        raise RuntimeError(
            "За 30 секунд на странице не появился блок занятий клиента (.bob-field).\n"
            + dump_page(driver, url)
        ) from None
    if driver.find_elements(By.ID, "loginform-username"):
        raise LoginRequired


def close_popover(driver) -> None:
    """Закрывает открытое окно урока нажатием на крестик в его заголовке."""
    buttons = [b for b in driver.find_elements(By.CSS_SELECTOR, ".popover .popover-title a")
               if b.is_displayed()]
    if not buttons:
        return
    wait = WebDriverWait(driver, 5, poll_frequency=POLL)
    move_and_click(driver, wait, buttons[0], **FAST)
    try:
        wait.until(lambda d: not any(p.is_displayed() for p in d.find_elements(By.CSS_SELECTOR, ".popover")))
    except TimeoutException:
        # запасной вариант: функция сайта, которую вызывает сам крестик
        driver.execute_script("if (window.calendar_popover_close) calendar_popover_close();")


def read_topic(driver, lesson_id: str):
    """Кликает по дате урока, читает тему и закрывает окно крестиком.

    Возвращает тему ('' если её нет) или None, если окно не открылось.
    """
    cached = driver.execute_script(ATTR_TOPIC_JS, lesson_id)
    if cached:  # окно уже есть на странице, клик не нужен
        return cached["topic"]
    wait = WebDriverWait(driver, 15, poll_frequency=POLL)
    block = driver.find_element(By.CSS_SELECTOR, f'.bob-field[data-id="{lesson_id}"]')
    for _ in range(2):  # вторая попытка - если первый клик не открыл окно
        close_popover(driver)  # на случай, если от прошлого урока что-то осталось
        move_and_click(driver, wait, block, **FAST)
        try:
            found = WebDriverWait(driver, 4, poll_frequency=POLL).until(lambda d: d.execute_script(TOPIC_JS, lesson_id))
        except TimeoutException:
            continue
        close_popover(driver)
        return found["topic"]
    close_popover(driver)
    return None


def collect(driver, today: date) -> list[tuple[str, str]]:
    fields = driver.execute_script(FIELDS_JS)
    # отменённые уроки (статус 2) и будущие пропускаем
    wanted = [f for f in fields if f["date"] <= today.isoformat() and f["status"] != "2"]
    wanted.sort(key=lambda f: (f["date"], int(f["id"])))
    print(f"Уроков до {today:%d.%m.%Y}: {len(wanted)}")

    rows: dict[tuple[str, str], None] = {}  # без повторов, порядок сохраняется
    for number, field in enumerate(wanted, 1):
        topic = read_topic(driver, field["id"])
        text = NOT_OPENED if topic is None else (topic or NO_TOPIC)
        day = datetime.strptime(field["date"], "%Y-%m-%d").strftime("%d.%m.%Y")
        print(f"[{number}/{len(wanted)}] {day} - {text}")
        rows[(day, text)] = None
    return list(rows)


def write_file(path, rows, today: date) -> None:
    lines = []
    if rows:
        lines.append(f"Период: {rows[0][0]} - {today:%d.%m.%Y}")
        lines.append("")
    lines += [f"{day} - {text}" for day, text in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    arg = sys.argv[1] if len(sys.argv) > 1 else input("Ссылка или id клиента: ").strip()
    url = customer_url(arg)
    settings = get_settings()
    today = datetime.now(settings.timezone).date()
    path = settings.data_dir / f"topics_{customer_id(url)}.txt"

    driver = create_driver(settings.headless)
    rows: list[tuple[str, str]] = []
    try:
        open_customer(driver, url)
        rows = collect(driver, today)
    except LoginRequired:
        print("Нужен повторный вход: запустите python -m app.crm.auth")
    except RuntimeError as error:
        print(f"\n{error}")
    finally:
        driver.quit()
        if rows:
            write_file(path, rows, today)
            print(f"\nГотово: {path}")


if __name__ == "__main__":
    main()
