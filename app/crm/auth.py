"""Вход на сайт: по сохранённым куки или через форму логина + 2FA-код с почты (без мыши).

Для CLI-скриптов (client_topics.py) сохранён ручной вход: python -m app.crm.auth
"""
import json
from dataclasses import dataclass

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from app.config import get_settings
from app.crm.driver import create_driver
from app.crm.mouse import POLL, fast_click, fast_fill

LOGIN_USERNAME = (By.ID, "loginform-username")
LOGIN_PASSWORD = (By.ID, "loginform-password")
REMEMBER_ME = (By.ID, "loginform-rememberme")
CODE_2FA = (By.ID, "login2faform-code")
SUBMIT_BUTTON = (By.CSS_SELECTOR, 'button[name="login-button"]')


class LoginRequired(Exception):
    """Куки нет или они устарели."""


@dataclass(frozen=True)
class LoginResult:
    # ok | need_2fa | error | bad_code | expired
    status: str
    message: str = ""


def _wait_ready(driver, timeout: int = 15) -> None:
    WebDriverWait(driver, timeout, poll_frequency=POLL).until(
        lambda d: d.execute_script("return document.readyState") in ("interactive", "complete")
    )


def needs_auth(driver) -> bool:
    """На странице открыта форма логина или форма ввода 2FA-кода."""
    return bool(
        driver.find_elements(*LOGIN_USERNAME)
        or driver.find_elements(*CODE_2FA)
    )


def is_logged_in(driver) -> bool:
    """Вход выполнен, если на загруженной странице нет форм входа и 2FA."""
    _wait_ready(driver)
    on_site = driver.current_url.startswith(get_settings().base_url)
    return on_site and not needs_auth(driver)


def save_cookies(driver) -> None:
    get_settings().cookies_file.write_text(
        json.dumps(driver.get_cookies(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_cookies() -> list[dict]:
    file = get_settings().cookies_file
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else []


def open_with_cookies(driver, cookies: list[dict]) -> bool:
    """Подставляет куки в браузер и возвращает True, если сайт впустил."""
    base_url = get_settings().base_url
    if not driver.current_url.startswith(base_url):
        driver.get(base_url.rstrip("/") + "/favicon.ico")
    driver.delete_all_cookies()
    for raw in cookies:
        cookie = dict(raw)
        if cookie.get("expiry") is not None:
            cookie["expiry"] = int(cookie["expiry"])
        try:
            driver.add_cookie(cookie)
        except Exception:
            continue
    driver.get(base_url)
    return is_logged_in(driver)


def _ensure_remember_me(driver) -> None:
    """Мгновенно отмечает чекбокс «Запомнить меня» через JS."""
    driver.execute_script(
        "const el = document.getElementById('loginform-rememberme');"
        "if (el && !el.checked) {"
        "  const helper = el.parentElement && el.parentElement.querySelector('.iCheck-helper');"
        "  if (helper) helper.click();"
        "  else {"
        "    el.checked = true;"
        "    el.dispatchEvent(new Event('change', {bubbles: true}));"
        "  }"
        "}"
    )


def _read_form_error(driver) -> str:
    errors = driver.execute_script(
        "return [...document.querySelectorAll("
        "'.help-block-error, .has-error .help-block, .alert-danger')]"
        ".map(e => e.textContent.replace(/\\s+/g, ' ').trim())"
        ".filter(Boolean);"
    )
    return "; ".join(dict.fromkeys(errors))


def _is_stale(element) -> bool:
    try:
        _ = element.is_enabled()
        return False
    except StaleElementReferenceException:
        return True


def _submit_and_wait(driver, timeout: int = 20) -> None:
    wait = WebDriverWait(driver, 15, poll_frequency=POLL)
    old_error = _read_form_error(driver)
    button = fast_click(driver, wait, SUBMIT_BUTTON)

    def finished(d) -> bool:
        if _is_stale(button):
            return True
        current_error = _read_form_error(d)
        return bool(current_error and current_error != old_error)

    try:
        WebDriverWait(driver, timeout, poll_frequency=POLL).until(finished)
    except TimeoutException:
        pass
    _wait_ready(driver, timeout=timeout)


def submit_credentials(driver, email: str, password: str) -> LoginResult:
    """Открывает страницу входа, мгновенно заполняет поля, ставит RememberMe и жмёт «Войти»."""
    base_url = get_settings().base_url
    if driver.current_url.startswith(base_url):
        driver.delete_all_cookies()
    driver.get(base_url)
    _wait_ready(driver)

    if not driver.find_elements(*LOGIN_USERNAME):
        if is_logged_in(driver):
            return LoginResult("ok")
        return LoginResult("error", "На странице не найдена форма входа.")

    wait = WebDriverWait(driver, 15, poll_frequency=POLL)
    fast_fill(driver, wait, LOGIN_USERNAME, email)
    fast_fill(driver, wait, LOGIN_PASSWORD, password)
    _ensure_remember_me(driver)
    _submit_and_wait(driver)

    if driver.find_elements(*CODE_2FA):
        return LoginResult("need_2fa")
    if driver.find_elements(*LOGIN_USERNAME):
        err = _read_form_error(driver)
        return LoginResult("error", err or "Неверный логин или пароль.")
    if is_logged_in(driver):
        return LoginResult("ok")
    return LoginResult("error", "Не удалось подтвердить вход на сайт.")


def submit_2fa_code(driver, code: str) -> LoginResult:
    """Мгновенно вставляет код из письма и нажимает «Войти в кабинет»."""
    if not driver.find_elements(*CODE_2FA):
        if is_logged_in(driver):
            return LoginResult("ok")
        return LoginResult("expired", "Форма ввода кода уже закрыта. Начните вход заново.")

    wait = WebDriverWait(driver, 15, poll_frequency=POLL)
    fast_fill(driver, wait, CODE_2FA, code)
    _submit_and_wait(driver)

    if driver.find_elements(*CODE_2FA):
        err = _read_form_error(driver)
        return LoginResult("bad_code", err or "Неверный код. Попробуйте ввести его ещё раз.")
    if driver.find_elements(*LOGIN_USERNAME):
        return LoginResult("expired", "Время ввода кода истекло. Войдите заново.")
    if is_logged_in(driver):
        return LoginResult("ok")
    return LoginResult("error", "Не удалось завершить вход после ввода кода.")


def manual_login(driver) -> None:
    settings = get_settings()
    settings.require_credentials()
    driver.delete_all_cookies()
    driver.get(settings.base_url)
    wait = WebDriverWait(driver, 15, poll_frequency=POLL)
    fast_fill(driver, wait, LOGIN_USERNAME, settings.email)
    fast_fill(driver, wait, LOGIN_PASSWORD, settings.password_lk)
    _ensure_remember_me(driver)
    input(
        "Нажмите «Войти», введите код с почты (если запросит),\n"
        "дождитесь личного кабинета и нажмите Enter здесь..."
    )
    driver.get(settings.base_url)
    if not is_logged_in(driver):
        raise RuntimeError("Вход не выполнен, куки не сохранены")
    save_cookies(driver)


def main() -> None:
    driver = create_driver(headless=False)
    try:
        cookies = load_cookies()
        if cookies and open_with_cookies(driver, cookies):
            print("Вошли по куки")
            save_cookies(driver)
        else:
            print("Куки нет или они не подошли, нужен вход по паролю")
            manual_login(driver)
            print(f"Куки сохранены в {get_settings().cookies_file.name}")
        input("Нажмите Enter, чтобы закрыть браузер...")
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
