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
