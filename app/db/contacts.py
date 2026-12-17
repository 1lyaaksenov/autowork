"""Репозиторий контакт-листов (для автоотправки анонсов и поиска замены среди тьюторов)."""
import sqlite3

from app.db.database import Database
from app.db.models import ContactItem, ContactList
from app.db.users import VALID_ROLES

KIND_ASSISTANTS = "assistants"
KIND_TUTORS = "tutors"
KIND_CUSTOM = "custom"
VALID_LIST_KINDS = {KIND_ASSISTANTS, KIND_TUTORS, KIND_CUSTOM}

LIST_KIND_LABELS = {
    KIND_ASSISTANTS: "Ассистенты",
    KIND_TUTORS: "Тьюторы",
    KIND_CUSTOM: "Общий список",
}

LIST_KIND_ICONS = {
    KIND_ASSISTANTS: "🧑‍💻",
    KIND_TUTORS: "👨‍🏫",
    KIND_CUSTOM: "📁",
}


class ContactRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _row_to_list(row: sqlite3.Row) -> ContactList:
        return ContactList(
            id=row["id"],
            owner_id=row["owner_id"],
            name=row["name"],
            kind=row["kind"],
            is_shared=bool(row["is_shared"]),
            items_count=int(row["items_count"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_item(row: sqlite3.Row) -> ContactItem:
        return ContactItem(
            id=row["id"],
            list_id=row["list_id"],
            target_user_id=row["target_user_id"],
            tg_user_id=row["tg_user_id"],
            tg_peer=row["tg_peer"],
            tg_topic_id=row["tg_topic_id"],
            crm_name=row["crm_name"],
            role=row["role"],
            label=row["label"],
            is_active=bool(row["is_active"]),
            created_at=row["created_at"],
        )

    @staticmethod
    def _clean_text(value: str | None) -> str | None:
        cleaned = " ".join((value or "").split())
        return cleaned or None

    @staticmethod
    def _normalize_peer(tg_user_id: int | None, tg_peer: str | None) -> str | None:
        raw = (tg_peer or "").strip()
        if raw:
            if raw.lstrip("-").isdigit():
                return raw
            return raw if raw.startswith("@") else f"@{raw}"
        if tg_user_id is not None:
            return str(tg_user_id)
        return None

    # --- списки контактов ---------------------------------------------------
    def create_list(self, owner_id: int, name: str, kind: str = KIND_CUSTOM) -> ContactList:
        if kind not in VALID_LIST_KINDS:
            raise ValueError(f"Неизвестный тип списка: {kind}")
        clean_name = self._clean_text(name)
        if not clean_name:
            raise ValueError("Название списка не может быть пустым.")
        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
            self.db.ensure_user_row(conn, owner_id)
            cur = conn.execute(
                """
                INSERT INTO contact_lists (owner_id, name, kind, is_shared, created_at, updated_at)
                VALUES (?, ?, ?, 0, ?, ?)
                """,
                (owner_id, clean_name, kind, now_iso, now_iso),
            )
            list_id = cur.lastrowid
        return self.get_list(list_id, owner_id)

    def get_list(self, list_id: int, owner_id: int | None = None) -> ContactList | None:
        query = """
            SELECT
                cl.*,
                (
                    SELECT COUNT(*) FROM contact_list_items ci
                    WHERE ci.list_id = cl.id AND ci.is_active = 1
                ) AS items_count
            FROM contact_lists cl
            WHERE cl.id = ?
        """
        params: list = [list_id]
        if owner_id is not None:
            query += " AND cl.owner_id = ?"
            params.append(owner_id)
        with self.db.connect() as conn:
            row = conn.execute(query, params).fetchone()
        return self._row_to_list(row) if row else None

    def list_lists(self, owner_id: int) -> list[ContactList]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    cl.*,
                    (
                        SELECT COUNT(*) FROM contact_list_items ci
                        WHERE ci.list_id = cl.id AND ci.is_active = 1
                    ) AS items_count
                FROM contact_lists cl
                WHERE cl.owner_id = ?
                ORDER BY cl.id ASC
                """,
                (owner_id,),
            ).fetchall()
        return [self._row_to_list(r) for r in rows]

    def rename_list(self, list_id: int, owner_id: int, new_name: str) -> ContactList | None:
        clean_name = self._clean_text(new_name)
        if not clean_name:
            raise ValueError("Название списка не может быть пустым.")
        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                UPDATE contact_lists
                SET name = ?, updated_at = ?
                WHERE id = ? AND owner_id = ?
                """,
                (clean_name, now_iso, list_id, owner_id),
            )
            if cur.rowcount == 0:
                return None
        return self.get_list(list_id, owner_id)

    def delete_list(self, list_id: int, owner_id: int) -> bool:
        with self.db.connect() as conn:
            cur = conn.execute(
                "DELETE FROM contact_lists WHERE id = ? AND owner_id = ?",
                (list_id, owner_id),
            )
        return cur.rowcount > 0

    # --- контакты внутри списка ---------------------------------------------
    def add_item(
        self,
        list_id: int,
        owner_id: int,
        label: str,
        role: str,
        crm_name: str | None = None,
        tg_user_id: int | None = None,
        tg_peer: str | None = None,
        tg_topic_id: int | None = None,
    ) -> ContactItem:
        if role not in VALID_ROLES:
            raise ValueError(f"Неизвестная роль: {role}")
        clean_label = self._clean_text(label)
        if not clean_label:
            raise ValueError("Короткое имя контакта не может быть пустым.")
        clean_crm = self._clean_text(crm_name)
        norm_peer = self._normalize_peer(tg_user_id, tg_peer)
        if tg_user_id is None and not norm_peer:
            raise ValueError("Укажите Telegram ID или @username контакта.")

        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
            owned = conn.execute(
                "SELECT id FROM contact_lists WHERE id = ? AND owner_id = ?",
                (list_id, owner_id),
            ).fetchone()
            if owned is None:
                raise ValueError("Контакт-лист не найден.")

            target_user_id = None
            if tg_user_id is not None:
                u = conn.execute(
                    "SELECT user_id, crm_name FROM users WHERE user_id = ?",
                    (tg_user_id,),
                ).fetchone()
                if u is not None:
                    target_user_id = tg_user_id
                    if clean_crm and not u["crm_name"]:
                        conn.execute(
                            "UPDATE users SET crm_name = ? WHERE user_id = ?",
                            (clean_crm, tg_user_id),
                        )

            try:
                cur = conn.execute(
                    """
                    INSERT INTO contact_list_items (
                        list_id, target_user_id, tg_user_id, tg_peer, tg_topic_id,
                        crm_name, role, label, is_active, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        list_id,
                        target_user_id,
                        tg_user_id,
                        norm_peer,
                        tg_topic_id,
                        clean_crm,
                        role,
                        clean_label,
                        now_iso,
                    ),
                )
            except sqlite3.IntegrityError:
                raise ValueError("Этот контакт уже добавлен в выбранный список.") from None

            conn.execute(
                "UPDATE contact_lists SET updated_at = ? WHERE id = ?",
                (now_iso, list_id),
            )
            item_id = cur.lastrowid

        return self.get_item(item_id, owner_id)

    def get_item(self, item_id: int, owner_id: int) -> ContactItem | None:
        with self.db.connect() as conn:
            row = conn.execute(
                """
                SELECT ci.*
                FROM contact_list_items ci
                JOIN contact_lists cl ON cl.id = ci.list_id
                WHERE ci.id = ? AND cl.owner_id = ? AND ci.is_active = 1
                """,
                (item_id, owner_id),
            ).fetchone()
        return self._row_to_item(row) if row else None

    def list_items(self, list_id: int, owner_id: int) -> list[ContactItem]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT ci.*
                FROM contact_list_items ci
                JOIN contact_lists cl ON cl.id = ci.list_id
                WHERE ci.list_id = ? AND cl.owner_id = ? AND ci.is_active = 1
                ORDER BY ci.label COLLATE NOCASE ASC, ci.id ASC
                """,
                (list_id, owner_id),
            ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def update_item(
        self,
        item_id: int,
        owner_id: int,
        *,
        label: str | None = None,
        crm_name: str | None = ...,
        role: str | None = None,
        tg_user_id: int | None = ...,
        tg_peer: str | None = ...,
    ) -> ContactItem | None:
        existing = self.get_item(item_id, owner_id)
        if existing is None:
            return None

        new_label = self._clean_text(label) if label is not None else existing.label
        if not new_label:
            raise ValueError("Короткое имя не может быть пустым.")

        new_role = role if role is not None else existing.role
        if new_role not in VALID_ROLES:
            raise ValueError(f"Неизвестная роль: {new_role}")

        new_crm = existing.crm_name if crm_name is ... else self._clean_text(crm_name)
        new_tg_id = existing.tg_user_id if tg_user_id is ... else tg_user_id
        raw_peer = existing.tg_peer if tg_peer is ... else tg_peer
        new_peer = self._normalize_peer(new_tg_id, raw_peer)

        if new_tg_id is None and not new_peer:
            raise ValueError("Укажите Telegram ID или @username.")

        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
            target_user_id = None
            if new_tg_id is not None:
                u = conn.execute(
                    "SELECT user_id, crm_name FROM users WHERE user_id = ?",
                    (new_tg_id,),
                ).fetchone()
                if u is not None:
                    target_user_id = new_tg_id
                    if new_crm and not u["crm_name"]:
                        conn.execute(
                            "UPDATE users SET crm_name = ? WHERE user_id = ?",
                            (new_crm, new_tg_id),
                        )

            try:
                conn.execute(
                    """
                    UPDATE contact_list_items
                    SET label = ?, crm_name = ?, role = ?,
                        tg_user_id = ?, target_user_id = ?, tg_peer = ?
                    WHERE id = ?
                    """,
                    (new_label, new_crm, new_role, new_tg_id, target_user_id, new_peer, item_id),
                )
            except sqlite3.IntegrityError:
                raise ValueError("Контакт с таким Telegram ID / @username уже есть в этом списке.") from None

            conn.execute(
                "UPDATE contact_lists SET updated_at = ? WHERE id = ?",
                (now_iso, existing.list_id),
            )

        return self.get_item(item_id, owner_id)

    def delete_item(self, item_id: int, owner_id: int) -> bool:
        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
            row = conn.execute(
                """
                SELECT ci.id, ci.list_id
                FROM contact_list_items ci
                JOIN contact_lists cl ON cl.id = ci.list_id
                WHERE ci.id = ? AND cl.owner_id = ?
                """,
                (item_id, owner_id),
            ).fetchone()
            if row is None:
                return False
            conn.execute("DELETE FROM contact_list_items WHERE id = ?", (item_id,))
            conn.execute(
                "UPDATE contact_lists SET updated_at = ? WHERE id = ?",
                (now_iso, row["list_id"]),
            )
        return True

    # --- выборки для будущей отправки анонсов и поиска замены ---------------
    def list_items_by_role(self, owner_id: int, role: str) -> list[ContactItem]:
        """Все контакты нужной роли из списков админа (без дублей по tg_user_id/tg_peer)."""
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT ci.*
                FROM contact_list_items ci
                JOIN contact_lists cl ON cl.id = ci.list_id
                WHERE cl.owner_id = ? AND ci.role = ? AND ci.is_active = 1
                ORDER BY ci.label COLLATE NOCASE ASC, ci.id ASC
                """,
                (owner_id, role),
            ).fetchall()
        seen: set[tuple] = set()
        result: list[ContactItem] = []
        for r in rows:
            item = self._row_to_item(r)
            key = ("id", item.effective_tg_id) if item.effective_tg_id else ("peer", (item.tg_peer or "").lower())
            if key in seen:
                continue
            seen.add(key)
            result.append(item)
        return result

    def find_by_crm_name(self, owner_id: int, crm_name: str, role: str | None = None) -> ContactItem | None:
        """Автоподбор контакта по «Фамилия Имя» из карточки урока в CRM."""
        clean = self._clean_text(crm_name)
        if not clean:
            return None
        query = """
            SELECT ci.*
            FROM contact_list_items ci
            JOIN contact_lists cl ON cl.id = ci.list_id
            WHERE cl.owner_id = ? AND ci.is_active = 1 AND ci.crm_name = ? COLLATE NOCASE
        """
        params: list = [owner_id, clean]
        if role is not None:
            query += " AND ci.role = ?"
            params.append(role)
        query += " ORDER BY ci.id ASC LIMIT 1"
        with self.db.connect() as conn:
            row = conn.execute(query, params).fetchone()
        return self._row_to_item(row) if row else None
