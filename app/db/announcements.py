"""Репозиторий отложенных отправок анонсов и форм уроков."""
import json
import sqlite3
from datetime import datetime, timedelta

from app.config import get_settings
from app.db.database import Database
from app.db.models import ScheduledAnnouncement


class AnnouncementRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    @property
    def db_path(self):
        return self.db.db_path

    @staticmethod
    def _row_to_item(row: sqlite3.Row) -> ScheduledAnnouncement:
        return ScheduledAnnouncement(
            id=row["id"],
            user_id=row["user_id"],
            source=row["source"],
            run_at_ts=row["run_at_ts"],
            run_at_iso=row["run_at_iso"],
            lesson_date=row["lesson_date"],
            lesson_time=row["lesson_time"],
            lesson_title=row["lesson_title"],
            lesson=json.loads(row["lesson_json"]),
            payload=json.loads(row["payload_json"]),
            send_to_crm=bool(row["send_to_crm"]),
            send_to_tg=bool(row["send_to_tg"]),
            contact_list_id=row["contact_list_id"],
            status=row["status"],
            last_error=row["last_error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create(
        self,
        user_id: int,
        source: str,
        run_at: datetime,
        lesson: dict,
        lesson_title: str,
        payload: dict,
        send_to_crm: bool = True,
        send_to_tg: bool = False,
        contact_list_id: int | None = None,
    ) -> ScheduledAnnouncement:
        localized = run_at.astimezone(get_settings().timezone)
        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
            self.db.ensure_user_row(conn, user_id)
            cur = conn.execute(
                """
                INSERT INTO scheduled_announcements (
                    user_id, source, run_at_ts, run_at_iso,
                    lesson_date, lesson_time, lesson_title,
                    lesson_json, payload_json,
                    send_to_crm, send_to_tg, contact_list_id,
                    status, last_error, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', '', ?, ?)
                """,
                (
                    user_id,
                    source,
                    int(localized.timestamp()),
                    localized.isoformat(timespec="seconds"),
                    lesson["date"],
                    lesson["time"],
                    lesson_title,
                    json.dumps(lesson, ensure_ascii=False),
                    json.dumps(payload, ensure_ascii=False),
                    int(send_to_crm),
                    int(send_to_tg),
                    contact_list_id,
                    now_iso,
                    now_iso,
                ),
            )
            row = conn.execute(
                "SELECT * FROM scheduled_announcements WHERE id = ?",
                (cur.lastrowid,),
            ).fetchone()
        return self._row_to_item(row)

    def get(self, task_id: int, user_id: int | None = None) -> ScheduledAnnouncement | None:
        with self.db.connect() as conn:
            if user_id is None:
                row = conn.execute(
                    "SELECT * FROM scheduled_announcements WHERE id = ?",
                    (task_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM scheduled_announcements WHERE id = ? AND user_id = ?",
                    (task_id, user_id),
                ).fetchone()
        return self._row_to_item(row) if row else None

    def list_pending(self, user_id: int | None = None) -> list[ScheduledAnnouncement]:
        with self.db.connect() as conn:
            if user_id is None:
                rows = conn.execute(
                    """
                    SELECT * FROM scheduled_announcements
                    WHERE status = 'pending'
                    ORDER BY run_at_ts ASC, id ASC
                    """
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM scheduled_announcements
                    WHERE user_id = ? AND status = 'pending'
                    ORDER BY run_at_ts ASC, id ASC
                    """,
                    (user_id,),
                ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def count_pending(self, user_id: int) -> int:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM scheduled_announcements WHERE user_id = ? AND status = 'pending'",
                (user_id,),
            ).fetchone()
        return int(row["cnt"]) if row else 0

    def reschedule(self, task_id: int, user_id: int, new_run_at: datetime) -> ScheduledAnnouncement | None:
        localized = new_run_at.astimezone(get_settings().timezone)
        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                UPDATE scheduled_announcements
                SET run_at_ts = ?, run_at_iso = ?, updated_at = ?
                WHERE id = ? AND user_id = ? AND status = 'pending'
                """,
                (
                    int(localized.timestamp()),
                    localized.isoformat(timespec="seconds"),
                    now_iso,
                    task_id,
                    user_id,
                ),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM scheduled_announcements WHERE id = ?",
                (task_id,),
            ).fetchone()
        return self._row_to_item(row)

    def cancel(self, task_id: int, user_id: int) -> bool:
        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                UPDATE scheduled_announcements
                SET status = 'canceled', updated_at = ?
                WHERE id = ? AND user_id = ? AND status = 'pending'
                """,
                (now_iso, task_id, user_id),
            )
        return cur.rowcount > 0

    def get_due(self, now_ts: int) -> list[ScheduledAnnouncement]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM scheduled_announcements
                WHERE status = 'pending' AND run_at_ts <= ?
                ORDER BY run_at_ts ASC, id ASC
                """,
                (now_ts,),
            ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def mark_running(self, task_id: int) -> bool:
        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                UPDATE scheduled_announcements
                SET status = 'running', updated_at = ?
                WHERE id = ? AND status = 'pending'
                """,
                (now_iso, task_id),
            )
        return cur.rowcount > 0

    def mark_finished(self, task_id: int, status: str, error: str = "") -> None:
        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
            conn.execute(
                """
                UPDATE scheduled_announcements
                SET status = ?, last_error = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, error[:1000], now_iso, task_id),
            )

    def recover_stuck(self, max_delay_minutes: int = 15) -> None:
        """После перезапуска бота разбирает задачи, застрявшие в статусе running."""
        now = datetime.now(get_settings().timezone)
        cutoff_ts = int((now - timedelta(minutes=max_delay_minutes)).timestamp())
        now_iso = self.db.now_iso()
        with self.db.connect() as conn:
            conn.execute(
                """
                UPDATE scheduled_announcements
                SET status = 'pending', updated_at = ?
                WHERE status = 'running' AND run_at_ts >= ?
                """,
                (now_iso, cutoff_ts),
            )
            conn.execute(
                """
                UPDATE scheduled_announcements
                SET status = 'failed',
                    last_error = 'Прервано перезапуском бота',
                    updated_at = ?
                WHERE status = 'running' AND run_at_ts < ?
                """,
                (now_iso, cutoff_ts),
            )

    def prune_old(self, keep_days: int = 30) -> int:
        """Удаляет старые завершённые/отменённые задачи для экономии диска."""
        cutoff = (datetime.now(get_settings().timezone) - timedelta(days=keep_days)).isoformat(timespec="seconds")
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                DELETE FROM scheduled_announcements
                WHERE status IN ('done', 'dry_run', 'failed', 'canceled')
                  AND updated_at < ?
                """,
                (cutoff,),
            )
        return cur.rowcount
