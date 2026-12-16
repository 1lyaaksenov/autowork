"""Настройки из переменных окружения (.env)."""
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def _flag(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


def _int_or_none(name: str) -> int | None:
    raw = (os.getenv(name) or "").strip()
    return int(raw) if raw else None


def _chat_id(name: str) -> int | str | None:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return None
    if raw.lstrip("-").isdigit():
        return int(raw)
    return raw


@dataclass(frozen=True)
class Settings:
    base_url: str
    email: str | None
    password_lk: str | None
    bot_token: str | None
    admin_id: int | None
    cookie_secret: str | None
    pyrogram_api_id: int | None
    pyrogram_api_hash: str | None
    pyrogram_proxy: str | None
    report_chat_id: int | str | None
    report_topic_id: int | None
    headless: bool        # скрытый браузер (по умолчанию окно видно, оно нужно для формы урока)
    allow_save: bool      # разрешить боту нажимать «Сохранить» в форме урока
    session_ttl_minutes: int
    max_sessions: int
    cookies_file: Path    # для CLI-скриптов (client_topics.py)
    cookies_dir: Path     # зашифрованные куки пользователей бота
    pyrogram_dir: Path    # файлы сессий Pyrogram пользователей
    roles_file: Path      # выбранные роли пользователей (tutor / assistant)
    notes_db: Path        # SQLite-база личных и общих заметок
    data_dir: Path        # куки и файлы результатов (в Docker - том /data)
    timezone: ZoneInfo
    scheduler_db: Path

    def require_bot(self) -> None:
        if not self.bot_token:
            raise SystemExit("Заполните BOT_TOKEN в файле .env")

    def require_credentials(self) -> None:
        if not self.email or not self.password_lk:
            raise SystemExit("Заполните EMAIL и PASSWORD_LK в файле .env")


@lru_cache
def get_settings() -> Settings:
    load_dotenv(ROOT / ".env", override=True)
    data_dir = Path(os.getenv("DATA_DIR") or ROOT)
    return Settings(
        base_url=os.getenv("BASE_URL", "https://kiberonevladimir.s20.online/"),
        email=os.getenv("EMAIL"),
        password_lk=os.getenv("PASSWORD_LK"),
        bot_token=os.getenv("BOT_TOKEN"),
        admin_id=_int_or_none("ADMIN_ID"),
        cookie_secret=(os.getenv("COOKIE_SECRET") or "").strip() or None,
        pyrogram_api_id=_int_or_none("PYROGRAM_API_ID"),
        pyrogram_api_hash=(os.getenv("PYROGRAM_API_HASH") or "").strip() or None,
        pyrogram_proxy=(os.getenv("PYROGRAM_PROXY") or "").strip() or None,
        report_chat_id=_chat_id("REPORT_CHAT_ID"),
        report_topic_id=_int_or_none("REPORT_TOPIC_ID"),
        headless=_flag("HEADLESS", "0"),
        allow_save=_flag("ALLOW_SAVE", "0"),
        session_ttl_minutes=max(1, int(os.getenv("SESSION_TTL_MINUTES", "40"))),
        max_sessions=max(1, int(os.getenv("MAX_SESSIONS", "3"))),
        cookies_file=data_dir / "cookies.json",
        cookies_dir=data_dir / "cookies",
        pyrogram_dir=data_dir / "pyrogram",
        roles_file=data_dir / "user_roles.json",
        notes_db=data_dir / "notes.db",
        data_dir=data_dir,
        timezone=ZoneInfo(os.getenv("TIMEZONE", "Europe/Moscow")),
        scheduler_db=data_dir / "scheduled_announcements.db",
    )
