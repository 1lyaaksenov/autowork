"""SQLite-хранилище личных и общих (админских) заметок пользователей."""
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app.config import get_settings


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


class NotesStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or get_settings().notes_db
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._seen_users: set[int] = set()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_id INTEGER NOT NULL,
                    is_global INTEGER NOT NULL DEFAULT 0,
                    text TEXT NOT NULL,
                    done INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS global_note_states (
                    note_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    done INTEGER NOT NULL DEFAULT 0,
                    hidden INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (note_id, user_id),
                    FOREIGN KEY (note_id) REFERENCES notes(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS known_users (
                    user_id INTEGER PRIMARY KEY,
                    last_seen TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_notes_owner_global
                ON notes (is_global, owner_id)
                """
            )

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(get_settings().timezone).isoformat(timespec="seconds")

    @staticmethod
    def _row_to_item(row: sqlite3.Row) -> NoteItem:
        return NoteItem(
            id=row["id"],
            owner_id=row["owner_id"],
            is_global=bool(row["is_global"]),
            text=row["text"],
            done=bool(row["user_done"]),
            done_count=int(row["done_count"] or 0),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def register_user(self, user_id: int) -> None:
        """Запоминает user_id для рассылки уведомлений об общих заметках (пишет в БД раз за запуск)."""
        if user_id in self._seen_users:
            return
        now_iso = self._now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO known_users (user_id, last_seen)
                VALUES (?, ?)
                ON CONFLICT(user_id) DO UPDATE SET last_seen = excluded.last_seen
                """,
                (user_id, now_iso),
            )
        self._seen_users.add(user_id)

    def list_known_users(self) -> list[int]:
        """Возвращает всех известных пользователей бота (из notes.db и user_roles.json)."""
        with self._connect() as conn:
            rows = conn.execute("SELECT user_id FROM known_users").fetchall()
        users = {int(r["user_id"]) for r in rows}

        roles_file = getattr(get_settings(), "roles_file", None)
        if roles_file and roles_file.is_file():
            try:
                data = json.loads(roles_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    for key in data:
                        if str(key).isdigit():
                            users.add(int(key))
            except (ValueError, OSError):
                pass
        return sorted(users)

    def create_personal(self, user_id: int, text: str) -> NoteItem:
        now_iso = self._now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO notes (owner_id, is_global, text, done, created_at, updated_at)
                VALUES (?, 0, ?, 0, ?, ?)
                """,
                (user_id, text, now_iso, now_iso),
            )
            note_id = cur.lastrowid
        return self.get_note(note_id, user_id)

    def create_global(self, admin_id: int, text: str) -> NoteItem:
        now_iso = self._now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO notes (owner_id, is_global, text, done, created_at, updated_at)
                VALUES (?, 1, ?, 0, ?, ?)
                """,
                (admin_id, text, now_iso, now_iso),
            )
            note_id = cur.lastrowid
        return self.get_note(note_id, admin_id)

    def list_notes(self, user_id: int) -> list[NoteItem]:
        """Все доступные пользователю заметки: сначала активные (общие выше), затем выполненные."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    n.id, n.owner_id, n.is_global, n.text, n.created_at, n.updated_at,
                    CASE
                        WHEN n.is_global = 1 THEN COALESCE(s.done, 0)
                        ELSE n.done
                    END AS user_done,
                    CASE
                        WHEN n.is_global = 1 THEN (
                            SELECT COUNT(*) FROM global_note_states gs
                            WHERE gs.note_id = n.id AND gs.done = 1
                        )
                        ELSE 0
                    END AS done_count
                FROM notes n
                LEFT JOIN global_note_states s
                    ON s.note_id = n.id AND s.user_id = ?
                WHERE (n.is_global = 0 AND n.owner_id = ?)
                   OR (n.is_global = 1 AND COALESCE(s.hidden, 0) = 0)
                ORDER BY user_done ASC, n.is_global DESC, n.id DESC
                """,
                (user_id, user_id),
            ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def get_note(self, note_id: int, user_id: int) -> NoteItem | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    n.id, n.owner_id, n.is_global, n.text, n.created_at, n.updated_at,
                    CASE
                        WHEN n.is_global = 1 THEN COALESCE(s.done, 0)
                        ELSE n.done
                    END AS user_done,
                    CASE
                        WHEN n.is_global = 1 THEN (
                            SELECT COUNT(*) FROM global_note_states gs
                            WHERE gs.note_id = n.id AND gs.done = 1
                        )
                        ELSE 0
                    END AS done_count
                FROM notes n
                LEFT JOIN global_note_states s
                    ON s.note_id = n.id AND s.user_id = ?
                WHERE n.id = ?
                  AND (
                      (n.is_global = 0 AND n.owner_id = ?)
                      OR (n.is_global = 1 AND COALESCE(s.hidden, 0) = 0)
                  )
                """,
                (user_id, note_id, user_id),
            ).fetchone()
        return self._row_to_item(row) if row else None

    def toggle_done(self, note_id: int, user_id: int) -> NoteItem | None:
        """Переключает статус выполнения для текущего пользователя."""
        now_iso = self._now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, owner_id, is_global, done FROM notes WHERE id = ?",
                (note_id,),
            ).fetchone()
            if row is None:
                return None

            if row["is_global"]:
                conn.execute(
                    """
                    INSERT INTO global_note_states (note_id, user_id, done, hidden, updated_at)
                    VALUES (?, ?, 1, 0, ?)
                    ON CONFLICT(note_id, user_id) DO UPDATE SET
                        done = CASE WHEN done = 1 THEN 0 ELSE 1 END,
                        hidden = 0,
                        updated_at = excluded.updated_at
                    """,
                    (note_id, user_id, now_iso),
                )
            else:
                if row["owner_id"] != user_id:
                    return None
                new_done = 0 if row["done"] else 1
                conn.execute(
                    "UPDATE notes SET done = ?, updated_at = ? WHERE id = ?",
                    (new_done, now_iso, note_id),
                )
        return self.get_note(note_id, user_id)

    def update_text(self, note_id: int, user_id: int, is_admin: bool, new_text: str) -> NoteItem | None:
        """Меняет текст личной заметки (владелец) или общей заметки (только админ)."""
        now_iso = self._now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, owner_id, is_global FROM notes WHERE id = ?",
                (note_id,),
            ).fetchone()
            if row is None:
                return None
            if row["is_global"]:
                if not is_admin:
                    return None
            elif row["owner_id"] != user_id:
                return None

            conn.execute(
                "UPDATE notes SET text = ?, updated_at = ? WHERE id = ?",
                (new_text, now_iso, note_id),
            )
        return self.get_note(note_id, user_id)

    def delete_note(self, note_id: int, user_id: int, is_admin: bool) -> str | None:
        """Удаляет заметку: личную — навсегда, общую — для всех (админ) или скрывает у себя (пользователь)."""
        now_iso = self._now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, owner_id, is_global FROM notes WHERE id = ?",
                (note_id,),
            ).fetchone()
            if row is None:
                return None

            if not row["is_global"]:
                if row["owner_id"] != user_id:
                    return None
                conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
                return "deleted"

            if is_admin:
                conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
                return "deleted_global"

            conn.execute(
                """
                INSERT INTO global_note_states (note_id, user_id, done, hidden, updated_at)
                VALUES (?, ?, 0, 1, ?)
                ON CONFLICT(note_id, user_id) DO UPDATE SET
                    hidden = 1,
                    updated_at = excluded.updated_at
                """,
                (note_id, user_id, now_iso),
            )
            return "hidden"
