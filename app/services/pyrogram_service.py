"""Отправка отчёта от имени пользователя через Pyrogram (pyrofork).

Сессия хранится в DATA_DIR/pyrogram/<hmac>.session. После отправки клиент сразу
отключается, а no_updates=True не запускает фоновые потоки обновлений (экономия ОЗУ).
"""
import hashlib
import hmac
import inspect
import logging
import re
import sqlite3
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from pyrogram import Client

from pyrogram.errors import (
    AuthKeyUnregistered,
    PasswordHashInvalid,
    PeerIdInvalid,
    PhoneCodeExpired,
    PhoneCodeInvalid,
    PhoneNumberInvalid,
    SessionPasswordNeeded,
    Unauthorized,
)

from app.config import get_settings
from app.crm.cookie_store import _master_secret

log = logging.getLogger(__name__)
MAX_TG_LEN = 4096


class PyrogramNotConfigured(Exception):
    """В .env не заданы PYROGRAM_API_ID, PYROGRAM_API_HASH или REPORT_CHAT_ID."""


class PyrogramAuthRequired(Exception):
    """Для пользователя ещё нет активной сессии Pyrogram."""


class PyrogramAuthError(Exception):
    """Ошибка авторизации (неверный номер, код или пароль)."""


@dataclass
class _PendingAuth:
    client: Client
    phone: str
    phone_code_hash: str


def _split_chunks(text: str, limit: int = MAX_TG_LEN) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    current = ""
    for block in text.split("\n\n"):
        candidate = f"{current}\n\n{block}" if current else block
        if len(candidate) <= limit:
            current = candidate
        else:
            if current:
                chunks.append(current)
            if len(block) <= limit:
                current = block
            else:
                for i in range(0, len(block), limit):
                    chunks.append(block[i:i + limit])
                current = ""
    if current:
        chunks.append(current)
    return chunks


class PyrogramService:
    def __init__(self) -> None:
        self._pending: dict[int, _PendingAuth] = {}

    @staticmethod
    def is_configured() -> bool:
        s = get_settings()
        return bool(s.pyrogram_api_id and s.pyrogram_api_hash and s.report_chat_id is not None)

    @staticmethod
    def _session_base(user_id: int) -> Path:
        settings = get_settings()
        settings.pyrogram_dir.mkdir(parents=True, exist_ok=True)
        digest = hmac.new(
            _master_secret(),
            f"pyrogram-session:{user_id}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return settings.pyrogram_dir / digest

    def _session_file(self, user_id: int) -> Path:
        return Path(f"{self._session_base(user_id)}.session")

    def _delete_session(self, user_id: int) -> None:
        base = self._session_base(user_id)
        for suffix in (".session", ".session-journal"):
            with suppress(OSError):
                Path(f"{base}{suffix}").unlink(missing_ok=True)

    @staticmethod
    def _parse_proxy(raw: str | None) -> dict | None:
        if not raw:
            return None
        parsed = urlparse(raw)
        if not parsed.scheme or not parsed.hostname or not parsed.port:
            return None
        proxy: dict = {
            "scheme": parsed.scheme,
            "hostname": parsed.hostname,
            "port": parsed.port,
        }
        if parsed.username:
            proxy["username"] = parsed.username
        if parsed.password:
            proxy["password"] = parsed.password
        return proxy

    def _build_client(self, user_id: int) -> Client:
        s = get_settings()
        if not s.pyrogram_api_id or not s.pyrogram_api_hash:
            raise PyrogramNotConfigured
        return Client(
            name=str(self._session_base(user_id)),
            api_id=s.pyrogram_api_id,
            api_hash=s.pyrogram_api_hash,
            proxy=self._parse_proxy(s.pyrogram_proxy),
            no_updates=True,
        )

    async def send_report(self, user_id: int, text: str) -> None:
        """Отправляет текст отчёта в REPORT_CHAT_ID от имени пользователя."""
        settings = get_settings()
        if not self.is_configured():
            raise PyrogramNotConfigured
        if not self._session_file(user_id).is_file():
            raise PyrogramAuthRequired

        client = self._build_client(user_id)
        try:
            await client.connect()
            await client.get_me()
        except (Unauthorized, AuthKeyUnregistered, sqlite3.Error):
            with suppress(Exception):
                if client.is_connected:
                    await client.disconnect()
                elif getattr(client, "storage", None) and getattr(client.storage, "conn", None):
                    client.storage.conn.close()
            self._delete_session(user_id)
            raise PyrogramAuthRequired from None

        try:
            kwargs: dict = {}
            if settings.report_topic_id is not None:
                params = inspect.signature(client.send_message).parameters
                if "message_thread_id" in params:
                    kwargs["message_thread_id"] = settings.report_topic_id
                elif "reply_to_message_id" in params:
                    kwargs["reply_to_message_id"] = settings.report_topic_id

            for chunk in _split_chunks(text):
                try:
                    await client.send_message(settings.report_chat_id, chunk, **kwargs)
                except (PeerIdInvalid, ValueError):
                    # Прогреваем кеш диалогов, чтобы Pyrogram узнал access_hash чата
                    async for _ in client.get_dialogs(limit=100):
                        pass
                    await client.send_message(settings.report_chat_id, chunk, **kwargs)
        finally:
            if client.is_connected:
                with suppress(Exception):
                    await client.disconnect()

    async def start_login(self, user_id: int, phone: str) -> None:
        """Запрашивает код входа Telegram на номер телефона пользователя."""
        await self.cancel_login(user_id)
        self._delete_session(user_id)
        client = self._build_client(user_id)
        await client.connect()
        try:
            sent = await client.send_code(phone)
        except PhoneNumberInvalid:
            await client.disconnect()
            self._delete_session(user_id)
            raise PyrogramAuthError("Некорректный номер телефона. Укажите в формате +79991234567.") from None
        except Exception:
            await client.disconnect()
            self._delete_session(user_id)
            raise
        self._pending[user_id] = _PendingAuth(client=client, phone=phone, phone_code_hash=sent.phone_code_hash)

    async def verify_code(self, user_id: int, raw_code: str) -> str:
        """Проверяет код входа. Возвращает 'ok' или 'need_password'."""
        pending = self._pending.get(user_id)
        if pending is None:
            raise PyrogramAuthError("Сессия входа истекла. Нажмите «Отправить» ещё раз.")
        code = re.sub(r"\D", "", raw_code)
        if not code:
            raise PyrogramAuthError("Код должен содержать цифры.")
        try:
            await pending.client.sign_in(pending.phone, pending.phone_code_hash, code)
        except SessionPasswordNeeded:
            return "need_password"
        except PhoneCodeInvalid:
            raise PyrogramAuthError("Неверный код. Введите его ещё раз (через дефис или пробел):") from None
        except PhoneCodeExpired:
            await self.cancel_login(user_id)
            raise PyrogramAuthError("Код истёк. Нажмите «Да, отправить» и запросите новый.") from None

        await pending.client.disconnect()
        self._pending.pop(user_id, None)
        return "ok"

    async def verify_password(self, user_id: int, password: str) -> None:
        """Проверяет облачный пароль (2FA) Telegram."""
        pending = self._pending.get(user_id)
        if pending is None:
            raise PyrogramAuthError("Сессия входа истекла. Нажмите «Отправить» ещё раз.")
        try:
            await pending.client.check_password(password)
        except PasswordHashInvalid:
            raise PyrogramAuthError("Неверный облачный пароль. Попробуйте ещё раз:") from None
        await pending.client.disconnect()
        self._pending.pop(user_id, None)

    async def cancel_login(self, user_id: int) -> None:
        pending = self._pending.pop(user_id, None)
        if pending is not None:
            with suppress(Exception):
                if pending.client.is_connected:
                    await pending.client.disconnect()
            self._delete_session(user_id)

    async def close_all(self) -> None:
        for uid in list(self._pending):
            await self.cancel_login(uid)
