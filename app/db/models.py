"""Модели данных, возвращаемые репозиториями БД."""
from dataclasses import dataclass
from datetime import datetime

from app.config import get_settings


@dataclass(frozen=True)
class UserRecord:
    user_id: int
    tg_username: str | None
    tg_full_name: str
    crm_name: str | None
    role: str | None     # "tutor" | "assistant" | None
    is_admin: bool
    is_active: bool
    bot_blocked: bool
    created_at: str
    last_seen_at: str


@dataclass(frozen=True)
class ContactList:
    id: int
    owner_id: int
    name: str
    kind: str            # "assistants" | "tutors" | "custom"
    is_shared: bool
    items_count: int
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ContactItem:
    id: int
    list_id: int
    target_user_id: int | None   # ссылка на users(user_id), если человек заходил в бота
    tg_user_id: int | None       # числовой Telegram ID контакта
    tg_peer: str | None          # @username или строковый ID (для Pyrogram)
    tg_topic_id: int | None
    crm_name: str | None         # «Фамилия Имя» как в CRM
    role: str | None             # "tutor" | "assistant"
    label: str                   # сокращённое имя для кнопок
    is_active: bool
    created_at: str

    @property
    def effective_tg_id(self) -> int | None:
        return self.tg_user_id or self.target_user_id

    @property
    def pyrogram_target(self) -> int | str | None:
        """Цель для отправки через Pyrogram: приоритет у @username, иначе числовой ID."""
        if self.tg_peer and self.tg_peer.startswith("@"):
            return self.tg_peer
        if self.effective_tg_id is not None:
            return self.effective_tg_id
        return self.tg_peer


@dataclass(frozen=True)
class ScheduledAnnouncement:
    id: int
    user_id: int
    source: str          # "announce" | "lesson_done"
    run_at_ts: int
    run_at_iso: str
    lesson_date: str
    lesson_time: str
    lesson_title: str
    lesson: dict
    payload: dict
    send_to_crm: bool
    send_to_tg: bool
    contact_list_id: int | None
    status: str          # pending | running | done | dry_run | failed | canceled
    last_error: str
    created_at: str
    updated_at: str

    @property
    def run_at(self) -> datetime:
        return datetime.fromisoformat(self.run_at_iso).astimezone(get_settings().timezone)


@dataclass(frozen=True)
class NoteItem:
    id: int
    owner_id: int
    is_global: bool
    text: str
    done: bool
    done_count: int
    created_at: str
    updated_at: str
