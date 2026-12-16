"""Автономный консольный запуск и тестирование отправки/отложенной отправки анонса.

Примеры запуска:
  # 1) Интерактивный режим (использует cookies.json)
  python -m app.crm.announce_cli

  # 2) Видимый браузер, тестовый режим без сохранения, запуск через 1 минуту
  python -m app.crm.announce_cli --lesson 1 --homework "Тестовый анонс" --at "+1m" --headless 0 --allow-save 0 --keep-open

  # 3) От имени конкретного пользователя бота (зашифрованные куки из data/cookies/)
  python -m app.crm.announce_cli --user-id 123456789 --lesson 1 --homework "Анонс" --at "now" --allow-save 1

  # 4) Просмотр очереди и одиночный прогон созревших задач из БД бота
  python -m app.crm.announce_cli --list
  python -m app.crm.announce_cli --run-due
"""
import argparse
import logging
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from app.config import get_settings


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Консольный тест отправки и планировщика анонсов в CRM")
    p.add_argument("--user-id", type=int, default=None, help="Telegram user_id (использовать зашифрованные куки бота)")
    p.add_argument("--week-offset", type=int, default=0, help="Смещение недели: 0 текущая, 1 следующая, -1 прошлая")
    p.add_argument("--lesson", type=int, default=None, help="Номер урока из списка (начиная с 1)")
    p.add_argument("--homework", type=str, default=None, help="Текст анонса (домашнего задания)")
    p.add_argument("--topic", type=str, default=None, help="Тема урока (опционально)")
    p.add_argument("--at", type=str, default=None, help="Когда отправить: now | +1m | 18:30 | 19.12 15:00")
    p.add_argument("--headless", type=int, choices=(0, 1), default=None, help="Переопределить HEADLESS (0 или 1)")
    p.add_argument("--allow-save", type=int, choices=(0, 1), default=None, help="Переопределить ALLOW_SAVE (0 или 1)")
    p.add_argument("--keep-open", action="store_true", help="При HEADLESS=0 ждать Enter перед закрытием браузера")
    p.add_argument("--db", type=Path, default=None, help="Путь к тестовой SQLite БД (по умолчанию из config.py)")
    p.add_argument("--list", action="store_true", help="Показать все запланированные задачи в БД")
    p.add_argument("--run-due", action="store_true", help="Выполнить созревшие задачи из БД и выйти")
    return p


def _apply_cli_overrides(args: argparse.Namespace):
    """Применяет флаги --headless и --allow-save поверх кэшированного Settings из .env."""
    settings = get_settings()
    if args.headless is not None:
        object.__setattr__(settings, "headless", bool(args.headless))
    if args.allow_save is not None:
        object.__setattr__(settings, "allow_save", bool(args.allow_save))
    return settings


def _load_cli_cookies(user_id: int | None) -> list[dict]:
    from app.crm.auth import load_cookies
    from app.crm.cookie_store import load_user_cookies

    if user_id is not None:
        cookies = load_user_cookies(user_id)
        if not cookies:
            raise RuntimeError(f"Зашифрованные куки для user_id={user_id} не найдены в {get_settings().cookies_dir}")
        return cookies

    cookies = load_cookies()
    if not cookies:
        raise RuntimeError(
            f"Файл {get_settings().cookies_file} не найден или пуст. "
            "Запустите python -m app.crm.auth или передайте --user-id <tg_id>."
        )
    return cookies


def _open_driver_and_week(user_id: int | None, target_monday: date):
    from app.crm.auth import LoginRequired, open_with_cookies, save_cookies
    from app.crm.calendar import get_schedule, is_empty_makeup
    from app.crm.cookie_store import save_user_cookies
    from app.crm.driver import create_driver
    from app.services.schedule_service import go_to_week

    cookies = _load_cli_cookies(user_id)
    driver = create_driver(get_settings().headless)
    try:
        if not open_with_cookies(driver, cookies):
            raise LoginRequired("Куки устарели — войдите заново.")
        if user_id is not None:
            save_user_cookies(user_id, driver.get_cookies())
        else:
            save_cookies(driver)

        lessons = get_schedule(driver)
        lessons = go_to_week(driver, lessons, target_monday)
        ordered = sorted(
            (x for x in lessons if not is_empty_makeup(x)),
            key=lambda x: (x["date"], x["time"].zfill(13)),
        )
        return driver, ordered
    except BaseException:
        driver.quit()
        raise


def _execute_standalone(user_id: int | None, lesson: dict, payload: dict, keep_open: bool) -> dict:
    from app.crm.announce import apply_lesson_payload
    from app.services.schedule_service import monday_of

    target_monday = monday_of(date.fromisoformat(lesson["date"]))
    driver, week_lessons = _open_driver_and_week(user_id, target_monday)
    try:
        result = apply_lesson_payload(driver, week_lessons, lesson, payload)
        print(f"Результат: saved={result['saved']}, warnings={result['warnings']}")
        if keep_open and not get_settings().headless:
            input("Браузер открыт для проверки. Нажмите Enter, чтобы закрыть его...")
        return result
    finally:
        driver.quit()


def _cmd_list(store) -> None:
    from app.services.announce_service import format_run_at

    tasks = store.list_pending()
    if not tasks:
        print("В очереди нет запланированных задач.")
        return
    for t in tasks:
        print(f"#{t.id} | user={t.user_id} | {t.source} | {format_run_at(t.run_at)} | {t.lesson_title}")


def _cmd_run_due(store, keep_open: bool) -> None:
    now_ts = int(datetime.now(get_settings().timezone).timestamp())
    due = store.get_due(now_ts)
    if not due:
        print("Созревших задач нет.")
        return
    for task in due:
        print(f"Выполняю задачу #{task.id} ({task.lesson_title})...")
        if not store.mark_running(task.id):
            continue
        try:
            uid = None if task.user_id == 0 else task.user_id
            result = _execute_standalone(uid, task.lesson, task.payload, keep_open=keep_open)
            status = "done" if result["saved"] else "dry_run"
            store.mark_finished(task.id, status)
            print(f"Задача #{task.id} завершена: {status}")
        except Exception as exc:
            store.mark_finished(task.id, "failed", str(exc))
            print(f"Задача #{task.id} завершилась с ошибкой: {exc}", file=sys.stderr)


def main() -> None:
    args = _build_parser().parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    settings = _apply_cli_overrides(args)

    from app.db import AnnouncementRepository, Database
    from app.services.announce_service import format_lesson_title, format_run_at, parse_schedule_time
    from app.services.schedule_service import monday_of, today

    db = Database(args.db or settings.db_path)
    store = AnnouncementRepository(db)

    if args.list:
        _cmd_list(store)
        return

    if args.run_due:
        _cmd_run_due(store, keep_open=args.keep_open)
        return

    print(f"Режим: HEADLESS={int(settings.headless)}, ALLOW_SAVE={int(settings.allow_save)}, TZ={settings.timezone}")
    target_monday = monday_of(today()) + timedelta(weeks=args.week_offset)
    print(f"Загружаю расписание на неделю с {target_monday:%d.%m.%Y}...")

    driver, lessons = _open_driver_and_week(args.user_id, target_monday)
    driver.quit()  # закрываем на время ввода в консоли, чтобы не держать ОЗУ

    if not lessons:
        print("На выбранной неделе занятий не найдено.")
        return

    for idx, item in enumerate(lessons, 1):
        print(f"  {idx}. {format_lesson_title(item)}  [{item['subject']}]")

    if args.lesson is not None:
        choice = args.lesson
    else:
        choice = int(input("\nВыберите номер урока: ").strip())
    if not (1 <= choice <= len(lessons)):
        raise SystemExit("Некорректный номер урока.")
    lesson = lessons[choice - 1]
    title = format_lesson_title(lesson)

    homework = args.homework if args.homework is not None else input("Текст анонса (ДЗ): ").strip()
    if not homework:
        raise SystemExit("Текст анонса не может быть пустым.")
    topic = args.topic if args.topic is not None else input("Тема урока (Enter — пропустить): ").strip()
    when = args.at if args.at is not None else input("Когда отправить (now / +1m / 18:30 / 19.12 15:00): ").strip()

    payload = {"homework": homework, "topic": topic, "students": []}

    if when.lower() in {"", "now", "сейчас"}:
        print(f"\nЗапускаю отправку сейчас для «{title}»...")
        _execute_standalone(args.user_id, lesson, payload, keep_open=args.keep_open)
        return

    run_at = parse_schedule_time(when)
    cli_uid = args.user_id if args.user_id is not None else 0
    task = store.create(
        user_id=cli_uid,
        source="announce",
        run_at=run_at,
        lesson=lesson,
        lesson_title=title,
        payload=payload,
    )
    print(f"\nЗадача #{task.id} сохранена в {store.db_path}")
    print(f"Запланированное время: {format_run_at(task.run_at)}")
    print("Ожидаю наступления времени (Ctrl+C — выйти, задача останется в БД)...")

    try:
        while True:
            now = datetime.now(settings.timezone)
            remaining = int((task.run_at - now).total_seconds())
            if remaining <= 0:
                break
            print(f"  осталось {remaining} сек...", end="\r", flush=True)
            time.sleep(min(5, remaining))
        print("\nВремя наступило — запускаю отправку...")
        _cmd_run_due(store, keep_open=args.keep_open)
    except KeyboardInterrupt:
        print(f"\nОжидание прервано. Задача #{task.id} осталась в БД.")


if __name__ == "__main__":
    main()
