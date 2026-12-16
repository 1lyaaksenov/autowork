"""Репозиторий личных и общих (админских) заметок."""
import sqlite3

from app.db.database import Database
from app.db.models import NoteItem


class NotesRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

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

    def create_personal(self, user_id: int, text: str) -> NoteItem:
        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
            self.db.ensure_user_row(conn, user_id)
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
        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
            self.db.ensure_user_row(conn, admin_id)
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
        with self.db.connect() as conn:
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
        with self.db.connect() as conn:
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
        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT id, owner_id, is_global, done FROM notes WHERE id = ?",
                (note_id,),
            ).fetchone()
            if row is None:
                return None

            if row["is_global"]:
                self.db.ensure_user_row(conn, user_id)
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
        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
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
        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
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

            self.db.ensure_user_row(conn, user_id)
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
