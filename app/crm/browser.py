"""Изолированные браузерные сессии пользователей с автозакрытием по таймауту.

Для каждого активного пользователя запускается отдельный процесс Chrome со своим
хранилищем кук (полная изоляция сессий). Сессия живёт SESSION_TTL_MINUTES (по умолчанию
40 минут) после последней команды, после чего браузер закрывается и освобождает ОЗУ.

Все методы синхронные и вызываются через BrowserWorker.run(...) (один поток).
"""
import logging
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field

from selenium.common.exceptions import (
    NoAlertPresentException,
    UnexpectedAlertPresentException,
    WebDriverException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from app.config import get_settings
from app.crm.auth import (
    LoginRequired,
    LoginResult,
    needs_auth,
    open_with_cookies,
    submit_2fa_code,
    submit_credentials,
)
from app.crm.calendar import ensure_week_view, get_schedule, get_week, week_dates
from app.crm.cookie_store import delete_user_cookies, load_user_cookies, save_user_cookies
from app.crm.driver import create_driver
from app.crm.mouse import POLL

log = logging.getLogger(__name__)


class SessionExpired(Exception):
    """Сессия пользователя была закрыта по таймауту неактивности (40 минут)."""


@dataclass
class UserSession:
    user_id: int
    driver: object
    calendar_url: str | None = None
    auth_in_progress: bool = False
    last_activity: float = field(default_factory=time.monotonic)

    def touch(self) -> None:
        self.last_activity = time.monotonic()


class CrmBrowser:
    def __init__(self) -> None:
        self._sessions: dict[int, UserSession] = {}
        self._on_expire: Callable[[int], None] | None = None

    def set_on_expire(self, callback: Callable[[int], None]) -> None:
        """Коллбэк, вызываемый при закрытии/вытеснении сессии пользователя."""
        self._on_expire = callback

    def has_session(self, user_id: int) -> bool:
        return user_id in self._sessions

    # --- жизненный цикл сессий ----------------------------------------------
    @staticmethod
    def _is_alive(driver) -> bool:
        try:
            return bool(driver.window_handles)
        except WebDriverException:
            return False

    def _evict_if_needed(self, exclude_user_id: int) -> None:
        self.cleanup_expired()
        limit = get_settings().max_sessions
        while len(self._sessions) >= limit:
            candidates = [s for s in self._sessions.values() if s.user_id != exclude_user_id]
            if not candidates:
                break
            # Сначала вытесняем неактивные (не в процессе 2FA) и самые старые
            candidates.sort(key=lambda s: (s.auth_in_progress, s.last_activity))
            victim = candidates[0]
            log.info("Лимит сессий (%d): закрываю самую старую сессию user=%d", limit, victim.user_id)
            self._dispose_session(victim.user_id)

    def _create_session(self, user_id: int) -> UserSession:
        self._evict_if_needed(exclude_user_id=user_id)
        driver = create_driver(get_settings().headless)
        session = UserSession(user_id=user_id, driver=driver)
        self._sessions[user_id] = session
        return session

    def _dispose_session(self, user_id: int) -> None:
        session = self._sessions.pop(user_id, None)
        if session is None:
            return
        if self._on_expire:
            with suppress(Exception):
                self._on_expire(user_id)
        try:
            session.driver.quit()
        except Exception:
            log.exception("Не удалось закрыть браузер (user=%d)", user_id)

    def close_session(self, user_id: int) -> None:
        """Закрывает браузер конкретного пользователя."""
        self._dispose_session(user_id)

    def cleanup_expired(self) -> list[int]:
        """Закрывает сессии, неактивные дольше SESSION_TTL_MINUTES."""
        ttl = get_settings().session_ttl_minutes * 60
        now = time.monotonic()
        expired = [
            uid for uid, s in list(self._sessions.items())
            if now - s.last_activity >= ttl
        ]
        for uid in expired:
            log.info("Сессия user=%d истекла (%d мин бездействия)", uid, get_settings().session_ttl_minutes)
            self._dispose_session(uid)
        return expired

    def close(self) -> None:
        """Закрывает браузеры всех пользователей."""
        for uid in list(self._sessions):
            self._dispose_session(uid)

    @staticmethod
    def _goto(driver, url: str) -> None:
        """Открывает адрес. Если сайт спросил подтверждение ухода со страницы - соглашается."""
        try:
            driver.get(url)
        except UnexpectedAlertPresentException:
            try:
                driver.switch_to.alert.accept()
            except NoAlertPresentException:
                pass
            driver.get(url)

    # --- активация и авторизация --------------------------------------------
    def activate(self, user_id: int):
        """Возвращает живой браузер пользователя и продлевает таймер неактивности."""
        session = self._sessions.get(user_id)
        if session is None:
            raise SessionExpired
        if not self._is_alive(session.driver):
            self._dispose_session(user_id)
            raise SessionExpired
        session.touch()
        return session.driver

    def ensure_user(self, user_id: int):
        """Возвращает авторизованный браузер пользователя (запускает по куки при необходимости)."""
        session = self._sessions.get(user_id)
        if session is not None and session.auth_in_progress:
            self._dispose_session(user_id)
            session = None

        if session is not None:
            if self._is_alive(session.driver):
                session.touch()
                return session.driver
            self._dispose_session(user_id)

        cookies = load_user_cookies(user_id)
        if not cookies:
            raise LoginRequired

        session = self._create_session(user_id)
        driver = session.driver
        try:
            if not open_with_cookies(driver, cookies):
                delete_user_cookies(user_id)
                raise LoginRequired
            save_user_cookies(user_id, driver.get_cookies())
        except BaseException:
            self._dispose_session(user_id)
            raise

        session.touch()
        return driver

    def begin_login(self, user_id: int, email: str, password: str) -> LoginResult:
        """Первый шаг входа: открывает браузер пользователя и отправляет логин/пароль."""
        self._dispose_session(user_id)
        session = self._create_session(user_id)
        session.auth_in_progress = True
        driver = session.driver
        try:
            result = submit_credentials(driver, email, password)
            if result.status == "ok":
                save_user_cookies(user_id, driver.get_cookies())
                session.auth_in_progress = False
                session.touch()
            elif result.status == "need_2fa":
                session.touch()
            else:
                self._dispose_session(user_id)
            return result
        except BaseException:
            self._dispose_session(user_id)
            raise

    def finish_2fa(self, user_id: int, code: str) -> LoginResult:
        """Второй шаг входа: вводит код из письма в открытую сессию пользователя."""
        session = self._sessions.get(user_id)
        if session is None or not session.auth_in_progress:
            return LoginResult("expired", "Сессия входа истекла. Начните вход заново.")
        try:
            driver = self.activate(user_id)
        except SessionExpired:
            return LoginResult("expired", "Сессия входа истекла. Начните вход заново.")

        try:
            result = submit_2fa_code(driver, code)
            if result.status == "ok":
                save_user_cookies(user_id, driver.get_cookies())
                session.auth_in_progress = False
                session.touch()
            elif result.status == "bad_code":
                session.touch()
            else:
                self._dispose_session(user_id)
            return result
        except BaseException:
            self._dispose_session(user_id)
            raise

    # --- работа с календарём -----------------------------------------------
    def open_calendar(self, user_id: int, reuse_current: bool = False):
        """Открывает календарь недели для пользователя. Возвращает (драйвер, занятия)."""
        driver = self.ensure_user(user_id)
        session = self._sessions[user_id]
        base = get_settings().base_url

        # При листании недель календарь уже открыт — перезагружать страницу не нужно
        if (
            reuse_current
            and driver.find_elements(By.CSS_SELECTOR, ".fc-agendaWeek-view")
            and not needs_auth(driver)
            and week_dates(driver)
        ):
            session.touch()
            return driver, None

        for attempt in (1, 2):
            if session.calendar_url:
                try:  # быстрый путь: сразу адрес календаря
                    self._goto(driver, session.calendar_url)
                    if not needs_auth(driver):
                        ensure_week_view(driver, WebDriverWait(driver, 30, poll_frequency=POLL))
                        session.touch()
                        return driver, get_week(driver)
                except Exception:
                    log.warning("Быстрое открытие календаря не вышло (user=%d), открываю через меню", user_id)
                    session.calendar_url = None

            self._goto(driver, base)
            if needs_auth(driver):  # сессия на сайте истекла
                if attempt == 2 or not open_with_cookies(driver, load_user_cookies(user_id)):
                    delete_user_cookies(user_id)
                    self._dispose_session(user_id)
                    raise LoginRequired
                save_user_cookies(user_id, driver.get_cookies())
                continue

            lessons = get_schedule(driver)
            session.calendar_url = driver.current_url
            session.touch()
            return driver, lessons

        delete_user_cookies(user_id)
        self._dispose_session(user_id)
        raise LoginRequired

    def reset(self, user_id: int) -> None:
        """Убирает открытую форму в сессии пользователя, не закрывая сам браузер."""
        session = self._sessions.get(user_id)
        if session is None:
            return
        try:
            driver = self.activate(user_id)
            self._goto(driver, session.calendar_url or get_settings().base_url)
            session.touch()
        except (SessionExpired, WebDriverException):
            self._dispose_session(user_id)
