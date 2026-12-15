"""Хранение выбранной роли пользователя (тьютор / ассистент) в DATA_DIR/user_roles.json."""
import json
import os
import threading
from pathlib import Path

from app.config import get_settings

ROLE_TUTOR = "tutor"
ROLE_ASSISTANT = "assistant"
VALID_ROLES = {ROLE_TUTOR, ROLE_ASSISTANT}
ROLE_LABELS = {
    ROLE_TUTOR: "Тьютор",
    ROLE_ASSISTANT: "Ассистент",
}

_LOCK = threading.Lock()


def _roles_path() -> Path:
    return get_settings().roles_file


def _load_all() -> dict[str, str]:
    path = _roles_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def _save_all(data: dict[str, str]) -> None:
    path = _roles_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def get_user_role(user_id: int) -> str | None:
    with _LOCK:
        role = _load_all().get(str(user_id))
    return role if role in VALID_ROLES else None


def set_user_role(user_id: int, role: str) -> None:
    if role not in VALID_ROLES:
        raise ValueError(f"Неизвестная роль: {role}")
    with _LOCK:
        data = _load_all()
        data[str(user_id)] = role
        _save_all(data)
