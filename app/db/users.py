"""Репозиторий пользователей: роли (тьютор/ассистент), Telegram-профили и связка с CRM."""
import sqlite3

from app.db.database import Database
from app.db.models import UserRecord

ROLE_TUTOR = "tutor"
ROLE_ASSISTANT = "assistant"
VALID_ROLES = {ROLE_TUTOR, ROLE_ASSISTANT}
ROLE_LABELS = {
    ROLE_TUTOR: "Тьютор",
    ROLE_ASSISTANT: "Ассистент",
}


class UserRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _row_to_item(row: sqlite3.Row) -> UserRecord:
        return UserRecord(
            user_id=row["user_id"],
            tg_username=row["tg_username"],
            tg_full_name=row["tg_full_name"],
            crm_name=row["crm_name"],
            role=row["role"],
            is_admin=bool(row["is_admin"]),
            is_active=bool(row["is_active"]),
            bot_blocked=bool(row["bot_blocked"]),
            created_at=row["created_at"],
            last_seen_at=row["last_seen_at"],
        )

    def upsert_from_tg(
        self,
        user_id: int,
        username: str | None,
        full_name: str,
        is_admin: bool,
    ) -> UserRecord:
        """Создаёт или обновляет запись пользователя из события Telegram."""
        now_iso = self.db.now_iso()
        clean_username = (username or "").lstrip("@").strip() or None
        clean_name = (full_name or "").strip()
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO users (
                    user_id, tg_username, tg_full_name, is_admin,
                    is_active, bot_blocked, created_at, last_seen_at
                ) VALUES (?, ?, ?, ?, 1, 0, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    tg_username = excluded.tg_username,
                    tg_full_name = excluded.tg_full_name,
                    is_admin = excluded.is_admin,
                    bot_blocked = 0,
                    last_seen_at = excluded.last_seen_at
                """,
                (user_id, clean_username, clean_name, int(is_admin), now_iso, now_iso),
            )
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return self._row_to_item(row)

    def get(self, user_id: int) -> UserRecord | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return self._row_to_item(row) if row else None

    def get_role(self, user_id: int) -> str | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT role FROM users WHERE user_id = ?", (user_id,)).fetchone()
        role = row["role"] if row else None
        return role if role in VALID_ROLES else None

    def set_role(self, user_id: int, role: str) -> None:
        if role not in VALID_ROLES:
            raise ValueError(f"Неизвестная роль: {role}")
        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
            self.db.ensure_user_row(conn, user_id)
            conn.execute(
                "UPDATE users SET role = ?, last_seen_at = ? WHERE user_id = ?",
                (role, now_iso, user_id),
            )

    def set_crm_name(self, user_id: int, crm_name: str | None) -> None:
        """Сохраняет «Фамилия Имя» как в CRM (для авто-матчинга с карточками уроков)."""
        clean = " ".join((crm_name or "").split()) or None
        with self.db.connect() as conn:
            self.db.ensure_user_row(conn, user_id)
            conn.execute(
                "UPDATE users SET crm_name = ? WHERE user_id = ?",
                (clean, user_id),
            )

    def mark_bot_blocked(self, user_id: int, blocked: bool = True) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE users SET bot_blocked = ? WHERE user_id = ?",
                (int(blocked), user_id),
            )

    def list_by_role(self, role: str, active_only: bool = True) -> list[UserRecord]:
        """Возвращает тьюторов или ассистентов (для учёта и рассылок через юзербота)."""
        query = "SELECT * FROM users WHERE role = ?"
        params: list = [role]
        if active_only:
            query += " AND is_active = 1"
        query += " ORDER BY COALESCE(crm_name, tg_full_name), user_id"
        with self.db.connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._row_to_item(r) for r in rows]

    def find_by_crm_name(self, crm_name: str, role: str | None = None) -> UserRecord | None:
        """Ищет активного пользователя по «Фамилия Имя» из CRM."""
        clean = " ".join((crm_name or "").split())
        if not clean:
            return None
        query = "SELECT * FROM users WHERE is_active = 1 AND crm_name = ? COLLATE NOCASE"
        params: list = [clean]
        if role is not None:
            query += " AND role = ?"
            params.append(role)
        query += " LIMIT 1"
        with self.db.connect() as conn:
            row = conn.execute(query, params).fetchone()
        return self._row_to_item(row) if row else None

    def list_active_user_ids(self, exclude_blocked: bool = True) -> list[int]:
        """ID всех активных пользователей для уведомлений от бота."""
        query = "SELECT user_id FROM users WHERE is_active = 1"
        if exclude_blocked:
            query += " AND bot_blocked = 0"
        query += " ORDER BY user_id"
        with self.db.connect() as conn:
            rows = conn.execute(query).fetchall()
        return [int(r["user_id"]) for r in rows]
