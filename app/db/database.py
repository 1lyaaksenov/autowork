"""Подключение к единой SQLite-базе data/autowork.db, схема таблиц и миграция."""
import json
import logging
import sqlite3
from datetime import datetime
from pathlib import Path

from app.config import get_settings

log = logging.getLogger(__name__)

SCHEMA_VERSION = 2

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    user_id           INTEGER PRIMARY KEY,
    tg_username       TEXT,
    tg_full_name      TEXT NOT NULL DEFAULT '',
    crm_name          TEXT,
    role              TEXT CHECK (role IN ('tutor', 'assistant')),
    is_admin          INTEGER NOT NULL DEFAULT 0,
    is_active         INTEGER NOT NULL DEFAULT 1,
    bot_blocked       INTEGER NOT NULL DEFAULT 0,
    created_at        TEXT NOT NULL,
    last_seen_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_users_role_active
    ON users (role, is_active);

CREATE INDEX IF NOT EXISTS idx_users_crm_name
    ON users (crm_name COLLATE NOCASE);

CREATE INDEX IF NOT EXISTS idx_users_username
    ON users (tg_username COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS contact_lists (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id          INTEGER NOT NULL,
    name              TEXT NOT NULL,
    kind              TEXT NOT NULL DEFAULT 'assistants'
                      CHECK (kind IN ('assistants', 'tutors', 'custom')),
    is_shared         INTEGER NOT NULL DEFAULT 0,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    FOREIGN KEY (owner_id) REFERENCES users (user_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_contact_lists_owner
    ON contact_lists (owner_id, is_shared);

CREATE TABLE IF NOT EXISTS contact_list_items (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    list_id           INTEGER NOT NULL,
    target_user_id    INTEGER,
    tg_peer           TEXT,
    tg_topic_id       INTEGER,
    crm_name          TEXT,
    label             TEXT NOT NULL,
    is_active         INTEGER NOT NULL DEFAULT 1,
    created_at        TEXT NOT NULL,
    FOREIGN KEY (list_id) REFERENCES contact_lists (id) ON DELETE CASCADE,
    FOREIGN KEY (target_user_id) REFERENCES users (user_id) ON DELETE SET NULL,
    CHECK (target_user_id IS NOT NULL OR (tg_peer IS NOT NULL AND length(trim(tg_peer)) > 0))
);

CREATE INDEX IF NOT EXISTS idx_contact_items_list
    ON contact_list_items (list_id, is_active);

CREATE UNIQUE INDEX IF NOT EXISTS idx_contact_items_unique_user
    ON contact_list_items (list_id, target_user_id)
    WHERE target_user_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_contact_items_unique_peer
    ON contact_list_items (list_id, lower(tg_peer), COALESCE(tg_topic_id, 0))
    WHERE tg_peer IS NOT NULL;

CREATE TABLE IF NOT EXISTS scheduled_announcements (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           INTEGER NOT NULL,
    source            TEXT NOT NULL CHECK (source IN ('announce', 'lesson_done')),
    run_at_ts         INTEGER NOT NULL,
    run_at_iso        TEXT NOT NULL,
    lesson_date       TEXT NOT NULL,
    lesson_time       TEXT NOT NULL,
    lesson_title      TEXT NOT NULL,
    lesson_json       TEXT NOT NULL,
    payload_json      TEXT NOT NULL,
    send_to_crm       INTEGER NOT NULL DEFAULT 1,
    send_to_tg        INTEGER NOT NULL DEFAULT 0,
    contact_list_id   INTEGER,
    status            TEXT NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending', 'running', 'done', 'dry_run', 'failed', 'canceled')),
    last_error        TEXT NOT NULL DEFAULT '',
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE,
    FOREIGN KEY (contact_list_id) REFERENCES contact_lists (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_sched_status_run
    ON scheduled_announcements (status, run_at_ts);

CREATE INDEX IF NOT EXISTS idx_sched_user_status
    ON scheduled_announcements (user_id, status, run_at_ts);

CREATE TABLE IF NOT EXISTS userbot_deliveries (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_user_id    INTEGER NOT NULL,
    announcement_id   INTEGER,
    contact_list_id   INTEGER,
    target_user_id    INTEGER,
    tg_peer           TEXT NOT NULL,
    tg_topic_id       INTEGER,
    kind              TEXT NOT NULL DEFAULT 'announce'
                      CHECK (kind IN ('announce', 'tutor_ping', 'report', 'custom')),
    message_preview   TEXT NOT NULL DEFAULT '',
    status            TEXT NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending', 'sent', 'failed')),
    error             TEXT NOT NULL DEFAULT '',
    sent_at           TEXT,
    created_at        TEXT NOT NULL,
    FOREIGN KEY (sender_user_id) REFERENCES users (user_id) ON DELETE CASCADE,
    FOREIGN KEY (announcement_id) REFERENCES scheduled_announcements (id) ON DELETE SET NULL,
    FOREIGN KEY (contact_list_id) REFERENCES contact_lists (id) ON DELETE SET NULL,
    FOREIGN KEY (target_user_id) REFERENCES users (user_id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_deliveries_announcement
    ON userbot_deliveries (announcement_id, status);

CREATE INDEX IF NOT EXISTS idx_deliveries_sender_created
    ON userbot_deliveries (sender_user_id, created_at);

CREATE TABLE IF NOT EXISTS notes (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id          INTEGER NOT NULL,
    is_global         INTEGER NOT NULL DEFAULT 0,
    text              TEXT NOT NULL,
    done              INTEGER NOT NULL DEFAULT 0,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    FOREIGN KEY (owner_id) REFERENCES users (user_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_notes_owner_global
    ON notes (is_global, owner_id);

CREATE TABLE IF NOT EXISTS global_note_states (
    note_id           INTEGER NOT NULL,
    user_id           INTEGER NOT NULL,
    done              INTEGER NOT NULL DEFAULT 0,
    hidden            INTEGER NOT NULL DEFAULT 0,
    updated_at        TEXT NOT NULL,
    PRIMARY KEY (note_id, user_id),
    FOREIGN KEY (note_id) REFERENCES notes (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users (user_id) ON DELETE CASCADE
);
"""


class Database:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or get_settings().db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    @staticmethod
    def now_iso() -> str:
        return datetime.now(get_settings().timezone).isoformat(timespec="seconds")

    def ensure_user_row(self, conn: sqlite3.Connection, user_id: int) -> None:
        """Гарантирует наличие записи в users перед вставкой по внешнему ключу (например, из CLI)."""
        now_iso = self.now_iso()
        conn.execute(
            """
            INSERT OR IGNORE INTO users (
                user_id, tg_full_name, created_at, last_seen_at
            ) VALUES (?, '', ?, ?)
            """,
            (user_id, now_iso, now_iso),
        )

    def _init_db(self) -> None:
        with self.connect() as conn:
            current_version = conn.execute("PRAGMA user_version").fetchone()[0]
            conn.executescript(SCHEMA_SQL)
            if current_version == 0:
                self._import_legacy_files(conn)
            if current_version < 2:
                self._migrate_to_v2(conn)
            if current_version < SCHEMA_VERSION:
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @staticmethod
    def _migrate_to_v2(conn: sqlite3.Connection) -> None:
        """Добавляет tg_user_id и role в contact_list_items (безопасно для новой и старой БД)."""
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(contact_list_items)").fetchall()
        }
        if "tg_user_id" not in cols:
            conn.execute("ALTER TABLE contact_list_items ADD COLUMN tg_user_id INTEGER")
            conn.execute(
                """
                UPDATE contact_list_items
                SET tg_user_id = target_user_id
                WHERE tg_user_id IS NULL AND target_user_id IS NOT NULL
                """
            )
        if "role" not in cols:
            conn.execute(
                "ALTER TABLE contact_list_items ADD COLUMN role TEXT CHECK (role IN ('tutor', 'assistant'))"
            )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_contact_items_role
            ON contact_list_items (role, is_active)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_contact_items_crm_name
            ON contact_list_items (crm_name COLLATE NOCASE)
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_contact_items_unique_tg_id
            ON contact_list_items (list_id, tg_user_id)
            WHERE tg_user_id IS NOT NULL
            """
        )

    def _import_legacy_files(self, conn: sqlite3.Connection) -> None:
        """Одноразовый перенос данных из старых файлов (user_roles.json, scheduled_announcements.db, notes.db)."""
        base_dir = self.db_path.parent
        now_iso = self.now_iso()

        # 1. user_roles.json
        roles_file = base_dir / "user_roles.json"
        if roles_file.is_file():
            try:
                raw = json.loads(roles_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for uid_str, role in raw.items():
                        if str(uid_str).isdigit() and role in ("tutor", "assistant"):
                            uid = int(uid_str)
                            conn.execute(
                                """
                                INSERT INTO users (user_id, role, created_at, last_seen_at)
                                VALUES (?, ?, ?, ?)
                                ON CONFLICT(user_id) DO UPDATE SET role = COALESCE(users.role, excluded.role)
                                """,
                                (uid, role, now_iso, now_iso),
                            )
                    log.info("Перенесены роли из %s", roles_file.name)
            except Exception:
                log.exception("Не удалось перенести данные из %s", roles_file)

        # 2. scheduled_announcements.db
        old_sched = base_dir / "scheduled_announcements.db"
        if old_sched.is_file() and old_sched.resolve() != self.db_path.resolve():
            try:
                src = sqlite3.connect(old_sched)
                src.row_factory = sqlite3.Row
                rows = src.execute("SELECT * FROM scheduled_announcements").fetchall()
                for r in rows:
                    self.ensure_user_row(conn, r["user_id"])
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO scheduled_announcements (
                            id, user_id, source, run_at_ts, run_at_iso,
                            lesson_date, lesson_time, lesson_title,
                            lesson_json, payload_json, status, last_error,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            r["id"], r["user_id"], r["source"], r["run_at_ts"], r["run_at_iso"],
                            r["lesson_date"], r["lesson_time"], r["lesson_title"],
                            r["lesson_json"], r["payload_json"], r["status"], r["last_error"],
                            r["created_at"], r["updated_at"],
                        ),
                    )
                src.close()
                if rows:
                    log.info("Перенесено %d задач из %s", len(rows), old_sched.name)
            except Exception:
                log.exception("Не удалось перенести данные из %s", old_sched)

        # 3. notes.db
        old_notes = base_dir / "notes.db"
        if old_notes.is_file() and old_notes.resolve() != self.db_path.resolve():
            try:
                src = sqlite3.connect(old_notes)
                src.row_factory = sqlite3.Row
                for r in src.execute("SELECT user_id, last_seen FROM known_users").fetchall():
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO users (user_id, tg_full_name, created_at, last_seen_at)
                        VALUES (?, '', ?, ?)
                        """,
                        (r["user_id"], r["last_seen"], r["last_seen"]),
                    )
                notes_rows = src.execute("SELECT * FROM notes").fetchall()
                for r in notes_rows:
                    self.ensure_user_row(conn, r["owner_id"])
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO notes (
                            id, owner_id, is_global, text, done, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (r["id"], r["owner_id"], r["is_global"], r["text"], r["done"], r["created_at"], r["updated_at"]),
                    )
                for r in src.execute("SELECT * FROM global_note_states").fetchall():
                    self.ensure_user_row(conn, r["user_id"])
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO global_note_states (
                            note_id, user_id, done, hidden, updated_at
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        (r["note_id"], r["user_id"], r["done"], r["hidden"], r["updated_at"]),
                    )
                src.close()
                if notes_rows:
                    log.info("Перенесено %d заметок из %s", len(notes_rows), old_notes.name)
            except Exception:
                log.exception("Не удалось перенести данные из %s", old_notes)
