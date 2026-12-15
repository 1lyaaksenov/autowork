"""Сервис и фоновый планировщик отложенной отправки анонсов/форм в CRM."""
import asyncio
import logging
import re
from contextlib import suppress
from datetime import date, datetime, timedelta

from aiogram import Bot

from app.bot import keyboards as kb
from app.config import get_settings
from app.crm.announce import apply_lesson_payload
from app.crm.auth import LoginRequired
from app.crm.browser import CrmBrowser, SessionExpired
from app.crm.calendar import WEEKDAYS_SHORT, is_empty_makeup
from app.services.announce_store import AnnounceStore, ScheduledAnnouncement
from app.services.browser_worker import BrowserWorker
from app.services.lesson_service import LessonService
from app.services.schedule_service import fetch_week, go_to_week, monday_of

log = logging.getLogger(__name__)

POLL_INTERVAL_SECONDS = 15
PRUNE_EVERY_CYCLES = 240  # раз в ~1 час

RELATIVE_RE = re.compile(r"^\+\s*(\d+)\s*(м|мин|m|min|ч|час|часа|часов|h|д|дн|дня|дней|d)$", re.IGNORECASE)
TIME_ONLY_RE = re.compile(r"^(\d{1,2}):(\d{2})$")
WORD_TIME_RE = re.compile(r"^(сегодня|завтра)\s+(\d{1,2}):(\d{2})$", re.IGNORECASE)
DM_TIME_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?\s+(\d{1,2}):(\d{2})$")
ISO_TIME_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\s+(\d{1,2}):(\d{2})$")


def format_lesson_title(lesson: dict) -> str:
    day = date.fromisoformat(lesson["date"])
    return f"{WEEKDAYS_SHORT[day.weekday()]} {day:%d.%m} {lesson['time']} {lesson['group']}".strip()


def format_run_at(dt: datetime) -> str:
    tz = get_settings().timezone
    local = dt.astimezone(tz)
    return f"{WEEKDAYS_SHORT[local.weekday()]} {local:%d.%m.%Y %H:%M}"


def resolve_preset(preset: str, now: datetime | None = None) -> datetime:
    tz = get_settings().timezone
    now = (now or datetime.now(tz)).astimezone(tz).replace(second=0, microsecond=0)
    if preset == "+15m":
        return now + timedelta(minutes=15)
    if preset == "+1h":
        return now + timedelta(hours=1)
    if preset == "today18":
        candidate = now.replace(hour=18, minute=0)
        return candidate if candidate > now else candidate + timedelta(days=1)
    if preset == "tomorrow10":
        return (now + timedelta(days=1)).replace(hour=10, minute=0)
    raise ValueError(f"Неизвестный пресет времени: {preset}")


def parse_schedule_time(raw: str, now: datetime | None = None) -> datetime:
    """Разбирает время отложенной отправки в часовом поясе из .env.

    Поддерживаемые форматы:
    - +15м / +2ч / +1д (или +15m / +2h / +1d)
    - 18:30 (сегодня, или завтра если время уже прошло)
    - сегодня 18:30 / завтра 10:00
    - 19.12 15:00 / 19.12.2026 15:00 / 2026-12-19 15:00
    """
    tz = get_settings().timezone
    now = (now or datetime.now(tz)).astimezone(tz)
    text = " ".join((raw or "").strip().split())
    if not text:
        raise ValueError("Укажите дату и время отправки.")

    target: datetime | None = None

    if m := RELATIVE_RE.fullmatch(text):
        amount = int(m.group(1))
        unit = m.group(2).lower()
        if amount <= 0:
            raise ValueError("Интервал должен быть больше нуля.")
        if unit in {"м", "мин", "m", "min"}:
            target = now + timedelta(minutes=amount)
        elif unit in {"ч", "час", "часа", "часов", "h"}:
            target = now + timedelta(hours=amount)
        else:
            target = now + timedelta(days=amount)
        target = target.replace(second=0, microsecond=0)
        if target <= now:
            target = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    elif m := TIME_ONLY_RE.fullmatch(text):
        hour, minute = int(m.group(1)), int(m.group(2))
        target = _build_dt(now.year, now.month, now.day, hour, minute, tz)
        if target <= now:
            target += timedelta(days=1)
    elif m := WORD_TIME_RE.fullmatch(text):
        word = m.group(1).lower()
        hour, minute = int(m.group(2)), int(m.group(3))
        base_day = now.date() + (timedelta(days=1) if word == "завтра" else timedelta(days=0))
        target = _build_dt(base_day.year, base_day.month, base_day.day, hour, minute, tz)
    elif m := DM_TIME_RE.fullmatch(text):
        day, month = int(m.group(1)), int(m.group(2))
        year = int(m.group(3)) if m.group(3) else now.year
        hour, minute = int(m.group(4)), int(m.group(5))
        target = _build_dt(year, month, day, hour, minute, tz)
        if not m.group(3) and target <= now - timedelta(days=1):
            target = _build_dt(year + 1, month, day, hour, minute, tz)
    elif m := ISO_TIME_RE.fullmatch(text):
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hour, minute = int(m.group(4)), int(m.group(5))
        target = _build_dt(year, month, day, hour, minute, tz)
    else:
        raise ValueError(
            "Не удалось распознать время.\n"
            "Примеры: 18:30, завтра 10:00, 19.12 15:00, 19.12.2026 15:00 или +30м."
        )

    if target <= now:
        raise ValueError("Время отправки должно быть в будущем.")
    if target > now + timedelta(days=90):
        raise ValueError("Нельзя запланировать отправку дальше чем на 90 дней вперёд.")
    return target


def _build_dt(year: int, month: int, day: int, hour: int, minute: int, tz) -> datetime:
    try:
        return datetime(year, month, day, hour, minute, tzinfo=tz)
    except ValueError:
        raise ValueError("Некорректная дата или время (проверьте день, месяц и часы:минуты).") from None


# --- синхронные вызовы (запускаются строго через BrowserWorker.run) ---------
def fetch_announce_week(browser: CrmBrowser, user_id: int, monday: date | None = None) -> tuple[date, list[dict]]:
    """Загружает неделю и возвращает (понедельник, отсортированные занятия без пустых отработок)."""
    shown_monday, lessons = fetch_week(browser, user_id, monday)
    ordered = sorted(
        (x for x in lessons if not is_empty_makeup(x)),
        key=lambda x: (x["date"], x["time"].zfill(13)),
    )
    return shown_monday, ordered


def execute_payload_sync(
    browser: CrmBrowser,
    user_id: int,
    lesson: dict,
    payload: dict,
    close_if_opened: bool = False,
) -> dict:
    """Открывает CRM под аккаунтом user_id, заполняет форму урока и сохраняет при ALLOW_SAVE=1."""
    was_open = browser.has_session(user_id)
    try:
        driver, current_lessons = browser.open_calendar(user_id, reuse_current=was_open)
        target_monday = monday_of(date.fromisoformat(lesson["date"]))
        week_lessons = go_to_week(driver, current_lessons, target_monday)
        result = apply_lesson_payload(driver, week_lessons, lesson, payload)
        if not close_if_opened or was_open:
            browser.reset(user_id)
        return result
    finally:
        if close_if_opened and not was_open and browser.has_session(user_id):
            browser.close_session(user_id)


# --- фоновый планировщик ----------------------------------------------------
class AnnounceScheduler:
    def __init__(
        self,
        store: AnnounceStore,
        worker: BrowserWorker,
        browser: CrmBrowser,
        lessons: LessonService,
    ) -> None:
        self.store = store
        self.worker = worker
        self.browser = browser
        self.lessons = lessons
        self._notified_busy: set[int] = set()

    async def run_forever(self, bot: Bot) -> None:
        self.store.recover_stuck()
        cycle = 0
        while True:
            try:
                await self.process_due(bot)
                cycle += 1
                if cycle >= PRUNE_EVERY_CYCLES:
                    cycle = 0
                    self.store.prune_old()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Ошибка в цикле планировщика отложенных отправок")
            await asyncio.sleep(POLL_INTERVAL_SECONDS)

    async def process_due(self, bot: Bot | None = None) -> int:
        """Выполняет все созревшие задачи. Возвращает число обработанных задач."""
        now_ts = int(datetime.now(get_settings().timezone).timestamp())
        due = self.store.get_due(now_ts)
        processed = 0

        for task in due:
            if self.lessons.is_open(task.user_id):
                if bot and task.id not in self._notified_busy:
                    self._notified_busy.add(task.id)
                    with suppress(Exception):
                        await bot.send_message(
                            task.user_id,
                            f"⏳ Пора отправить отложенный анонс ({task.lesson_title}), "
                            "но у вас сейчас открыта форма проведения урока.\n"
                            "Отправка выполнится автоматически сразу после её закрытия.",
                        )
                continue

            self._notified_busy.discard(task.id)
            if not self.store.mark_running(task.id):
                continue

            processed += 1
            await self._run_single(task, bot)

        return processed

    async def _run_single(self, task: ScheduledAnnouncement, bot: Bot | None) -> None:
        log.info("Запуск отложенной отправки #%d (user=%d, lesson=%s)", task.id, task.user_id, task.lesson_title)
        try:
            result = await self.worker.run(
                execute_payload_sync,
                self.browser,
                task.user_id,
                task.lesson,
                task.payload,
                True,  # если браузер открывался только ради фоновой задачи — закрываем для экономии ОЗУ
            )
        except LoginRequired:
            err = "Сессия в CRM истекла — требуется повторный вход"
            self.store.mark_finished(task.id, "failed", err)
            log.warning("Отложенная отправка #%d не выполнена: LoginRequired (user=%d)", task.id, task.user_id)
            if bot:
                with suppress(Exception):
                    await bot.send_message(
                        task.user_id,
                        f"❌ Не удалось выполнить отложенную отправку ({task.lesson_title}):\n"
                        "сессия в CRM истекла. Войдите заново и запланируйте отправку повторно.",
                        reply_markup=kb.auth_menu(),
                    )
        except SessionExpired:
            err = "Сессия браузера прервалась во время выполнения"
            self.store.mark_finished(task.id, "failed", err)
            if bot:
                with suppress(Exception):
                    await bot.send_message(
                        task.user_id,
                        f"❌ Не удалось выполнить отложенную отправку ({task.lesson_title}): {err}.",
                        reply_markup=kb.main_menu(),
                    )
        except Exception as exc:
            log.exception("Ошибка выполнения отложенной отправки #%d (user=%d)", task.id, task.user_id)
            self.store.mark_finished(task.id, "failed", str(exc))
            if bot:
                with suppress(Exception):
                    await bot.send_message(
                        task.user_id,
                        f"❌ Ошибка отложенной отправки ({task.lesson_title}):\n{exc}",
                        reply_markup=kb.main_menu(),
                    )
        else:
            saved = result["saved"]
            warnings = result.get("warnings") or []
            status = "done" if saved else "dry_run"
            self.store.mark_finished(task.id, status)
            log.info("Отложенная отправка #%d завершена со статусом %s", task.id, status)

            if bot:
                warn_block = ("\n\n⚠️ " + "\n⚠️ ".join(warnings)) if warnings else ""
                if saved:
                    text = (
                        f"✅ Отложенная отправка выполнена и сохранена в CRM!\n"
                        f"Урок: {task.lesson_title}{warn_block}"
                    )
                else:
                    text = (
                        f"🧪 Отложенная отправка выполнена в тестовом режиме (ALLOW_SAVE=0).\n"
                        f"Форма для «{task.lesson_title}» заполнена, но кнопка «Сохранить» не нажималась.{warn_block}"
                    )
                with suppress(Exception):
                    await bot.send_message(task.user_id, text, reply_markup=kb.main_menu())
