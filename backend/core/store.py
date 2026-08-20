"""Lightweight JSON-file persistence layer with optional external stores.

All user-scoped data (memory, knowledge, chats, usage) is persisted under
DATA_DIR with a `{user_id}/{kind}/{key}.json` layout. This keeps the personal
platform fully operational without a database while still allowing an
optional Postgres/Qdrant upgrade path.
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA_DIR = Path(os.getenv("DATA_DIR", "./data")).resolve()

_lock = threading.RLock()


def data_dir() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR


def _user_dir(user_id: str) -> Path:
    safe = "".join(c for c in user_id if c.isalnum() or c in ("-", "_", ".")).strip(".")
    safe = safe or "anonymous"
    path = data_dir() / safe
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_json(rel_path: str, user_id: str = "anonymous", default: Any = None) -> Any:
    path = _user_dir(user_id) / rel_path
    with _lock:
        if not path.exists():
            return default
        try:
            with path.open("r", encoding="utf-8") as fh:
                return json.load(fh)
        except (json.JSONDecodeError, OSError):
            return default


def save_json(rel_path: str, value: Any, user_id: str = "anonymous") -> Path:
    path = _user_dir(user_id) / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with _lock:
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(value, fh, ensure_ascii=False, indent=2)
        tmp.replace(path)
    return path


def delete_path(rel_path: str, user_id: str = "anonymous") -> bool:
    path = _user_dir(user_id) / rel_path
    with _lock:
        if path.exists():
            if path.is_dir():
                import shutil

                shutil.rmtree(path)
            else:
                path.unlink()
            return True
    return False


def list_json_files(kind: str, user_id: str = "anonymous") -> List[Path]:
    base = _user_dir(user_id) / kind
    if not base.exists():
        return []
    return sorted(base.glob("*.json"))


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:16]}"


def blob_path(kind: str, key: str, user_id: str = "anonymous") -> Path:
    return _user_dir(user_id) / kind / f"{key}.json"


def ensure_blob(kind: str, key: str, default: Any, user_id: str = "anonymous") -> Any:
    path = _user_dir(user_id) / kind / f"{key}.json"
    with _lock:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", encoding="utf-8") as fh:
                json.dump(default, fh, ensure_ascii=False, indent=2)
            return default
        try:
            with path.open("r", encoding="utf-8") as fh:
                return json.load(fh)
        except (json.JSONDecodeError, OSError):
            return default


def read_upload_blob(kind: str, key: str, user_id: str = "anonymous") -> Optional[Path]:
    """Resolve a stored uploaded file (raw bytes, not JSON)."""
    path = _user_dir(user_id) / kind / key
    return path if path.exists() else None


def write_upload_blob(kind: str, key: str, data: bytes, user_id: str = "anonymous") -> Path:
    base = _user_dir(user_id) / kind
    base.mkdir(parents=True, exist_ok=True)
    path = base / key
    with _lock:
        path.write_bytes(data)
    return path


def global_json(name: str, default: Any = None) -> Any:
    path = data_dir() / name
    with _lock:
        if not path.exists():
            return default
        try:
            with path.open("r", encoding="utf-8") as fh:
                return json.load(fh)
        except (json.JSONDecodeError, OSError):
            return default


def save_global_json(name: str, value: Any) -> Path:
    path = data_dir() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with _lock:
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(value, fh, ensure_ascii=False, indent=2)
        tmp.replace(path)
    return path