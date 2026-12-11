"""Зашифрованное хранилище кук пользователей.

Для каждого Telegram-пользователя выводится собственный ключ шифрования (HKDF-SHA256
из секрета сервера и user_id), а имя файла хешируется через HMAC-SHA256.
Чужие куки нельзя расшифровать или подставить другому пользователю.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
from contextlib import suppress
from functools import lru_cache
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import get_settings


@lru_cache
def _master_secret() -> bytes:
    settings = get_settings()
    if settings.cookie_secret:
        return settings.cookie_secret.encode("utf-8")

    secret_file = settings.data_dir / ".cookie_secret"
    if secret_file.exists():
        raw = secret_file.read_text(encoding="utf-8").strip()
        if raw:
            return raw.encode("utf-8")

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    generated = secrets.token_urlsafe(48)
    secret_file.write_text(generated, encoding="utf-8")
    with suppress(OSError):
        os.chmod(secret_file, 0o600)
    return generated.encode("utf-8")


def _fernet(user_id: int) -> Fernet:
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=f"user:{user_id}".encode("utf-8"),
        info=b"autowork-crm-cookies-v1",
    )
    key = base64.urlsafe_b64encode(hkdf.derive(_master_secret()))
    return Fernet(key)


def _cookie_path(user_id: int) -> Path:
    digest = hmac.new(
        _master_secret(),
        f"cookie-file:{user_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return get_settings().cookies_dir / f"{digest}.enc"


def has_user_cookies(user_id: int) -> bool:
    path = _cookie_path(user_id)
    return path.is_file() and path.stat().st_size > 0


def save_user_cookies(user_id: int, cookies: list[dict]) -> None:
    path = _cookie_path(user_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"uid": user_id, "cookies": cookies}, ensure_ascii=False).encode("utf-8")
    token = _fernet(user_id).encrypt(payload)
    path.write_bytes(token)
    with suppress(OSError):
        os.chmod(path, 0o600)


def load_user_cookies(user_id: int) -> list[dict]:
    path = _cookie_path(user_id)
    if not path.is_file():
        return []
    try:
        raw = _fernet(user_id).decrypt(path.read_bytes())
        data = json.loads(raw.decode("utf-8"))
        if data.get("uid") != user_id:
            return []
        cookies = data.get("cookies")
        return cookies if isinstance(cookies, list) else []
    except (InvalidToken, ValueError, OSError):
        return []


def delete_user_cookies(user_id: int) -> None:
    with suppress(OSError):
        _cookie_path(user_id).unlink(missing_ok=True)
