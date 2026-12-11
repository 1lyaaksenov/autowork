"""Темы уроков клиента от первого занятия до сегодняшнего дня -> txt-файл (без мыши).

Запуск:  python -m app.crm.client_topics 8608
    или  python -m app.crm.client_topics https://kiberonevladimir.s20.online/teacher/5/customer/view?id=8608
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
from app.crm.mouse import POLL

NO_TOPIC = "(темы нет)"
NOT_OPENED = "(окно урока не открылось)"

FIELDS_JS = """
return [...document.querySelectorAll('.bob-field')].map(el => ({
    id: el.dataset.id, date: el.dataset.date, status: el.dataset.s
}));
"""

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

TOPIC_JS = """
const id = arguments[0];
const isMine = e => {
    const url = e.getAttribute('data-url') || '';
    return url.includes('lesson/update?id=' + id + '&') || url.endsWith('lesson/update?id=' + id);
};
for (const popover of document.querySelectorAll('.popover')) {
    if (!popover.getClientRects().length) continue;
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

CLOSE_POPOVER_JS = """
if (typeof window.calendar_popover_close === 'function') {
    window.calendar_popover_close();
}
document.querySelectorAll('.popover .popover-title a, .popover .close').forEach(b => {
    if (b.getClientRects().length) b.click();
});
"""


def customer_url(arg: str) -> str:
    if arg.startswith("http"):
        return arg
    return f"{get_settings().base_url.rstrip('/')}/teacher/5/customer/view?id={arg}"


def customer_id(url: str) -> str:
    match = re.search(r"id=(\d+)", url)
    return match.group(1) if match else "client"


def dump_page(driver, url: str) -> str:
    name = customer_id(url)
    (get_settings().data_dir / f"debug_{name}.html").write_text(driver.page_source, encoding="utf-8")
    driver.save_screenshot(str(get_settings().data_dir / f"debug_{name}.png"))
    tabs = driver.execute_script(
        "return [...document.querySelectorAll('.nav-tabs a, .nav-tabs li')]"
        ".map(e => e.textContent.replace(/\\s+/g, ' ').trim()).filter(Boolean).slice(0, 15);"
    )
    return (
        f"Адрес: {driver.current_url}\nЗаголовок: {driver.title}\n"
        f"Вкладки на странице: {tabs}\n"
        f"Сохранено: debug_{name}.html и debug_{name}.png (в папке проекта)"
    )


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
    """Мгновенно закрывает открытое окно урока через JS."""
    driver.execute_script(CLOSE_POPOVER_JS)
    try:
        WebDriverWait(driver, 2, poll_frequency=POLL).until(
            lambda d: not any(p.is_displayed() for p in d.find_elements(By.CSS_SELECTOR, ".popover"))
        )
    except TimeoutException:
        pass


def read_topic(driver, lesson_id: str):
    """Читает тему из кэша или мгновенным JS-кликом по дате урока."""
    cached = driver.execute_script(ATTR_TOPIC_JS, lesson_id)
    if cached:
        return cached["topic"]
    for _ in range(2):
        close_popover(driver)
        driver.execute_script(
            f'const el = document.querySelector(\'.bob-field[data-id="{lesson_id}"]\');'
            "if (el) el.click();"
        )
        try:
            found = WebDriverWait(driver, 4, poll_frequency=POLL).until(
                lambda d: d.execute_script(TOPIC_JS, lesson_id)
            )
        except TimeoutException:
            continue
        close_popover(driver)
        return found["topic"]
    close_popover(driver)
    return None


def collect(driver, today: date) -> list[tuple[str, str]]:
    fields = driver.execute_script(FIELDS_JS)
    wanted = [f for f in fields if f["date"] <= today.isoformat() and f["status"] != "2"]
    wanted.sort(key=lambda f: (f["date"], int(f["id"])))
    print(f"Уроков до {today:%d.%m.%Y}: {len(wanted)}")

    rows: dict[tuple[str, str], None] = {}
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
