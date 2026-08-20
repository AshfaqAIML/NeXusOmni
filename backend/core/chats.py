"""Conversation history persistence.

Chats are persisted as JSON blobs per user so history survives restarts
without Postgres. When DATABASE_URL is configured, messages are also written
to Postgres (see core.database.save_message).
"""
from __future__ import annotations

import time
import uuid
from typing import Dict, List, Optional

from core import store

CHATS_KIND = "chats"


def _meta(user_id: str) -> Dict[str, Dict]:
    return store.ensure_blob(CHATS_KIND, "meta", {}, user_id=user_id)


def _save_meta(user_id: str, meta: Dict[str, Dict]) -> None:
    store.save_json(f"{CHATS_KIND}/meta.json", meta, user_id=user_id)


def load(chat_id: str, user_id: str) -> List[Dict]:
    return store.ensure_blob(CHATS_KIND, f"{chat_id}", [], user_id=user_id)


def save_messages(chat_id: str, messages: List[Dict], user_id: str) -> None:
    store.save_json(f"{CHATS_KIND}/{chat_id}.json", messages[-60:], user_id=user_id)


def append_message(
    chat_id: str,
    role: str,
    content: str,
    user_id: str,
    meta: Optional[Dict] = None,
) -> List[Dict]:
    messages = load(chat_id, user_id)
    message = {"role": role, "content": content, "ts": time.time()}
    if meta:
        message.update(meta)
    messages.append(message)
    save_messages(chat_id, messages, user_id)

    meta_map = _meta(user_id)
    record = meta_map.setdefault(
        chat_id,
        {"chat_id": chat_id, "title": _title_for(content), "created_at": time.time(), "updated_at": time.time()},
    )
    record["updated_at"] = time.time()
    if meta and meta.get("model"):
        record["model"] = meta["model"]
    if meta and meta.get("routing_policy"):
        record["routing_policy"] = meta["routing_policy"]
    _save_meta(user_id, meta_map)
    return messages


def touch_model(chat_id: str, user_id: str, model: str) -> None:
    meta_map = _meta(user_id)
    record = meta_map.get(chat_id)
    if record:
        record["model"] = model
        record["updated_at"] = time.time()
        _save_meta(user_id, meta_map)


def list_chats(user_id: str, limit: int = 100) -> List[Dict]:
    meta_map = _meta(user_id)
    chats = list(meta_map.values())
    chats.sort(key=lambda c: c.get("updated_at", 0), reverse=True)
    return chats[:limit]


def get(chat_id: str, user_id: str) -> Optional[Dict]:
    return _meta(user_id).get(chat_id)


def delete(chat_id: str, user_id: str) -> bool:
    meta_map = _meta(user_id)
    if chat_id not in meta_map:
        return False
    del meta_map[chat_id]
    _save_meta(user_id, meta_map)
    store.delete_path(f"{CHATS_KIND}/{chat_id}.json", user_id=user_id)
    return True


def delete_all(user_id: str) -> int:
    meta_map = _meta(user_id)
    count = len(meta_map)
    _save_meta(user_id, {})
    store.delete_path(CHATS_KIND, user_id=user_id)
    return count


def _title_for(content: str) -> str:
    cleaned = " ".join(content.split())
    if len(cleaned) <= 60:
        return cleaned or "New chat"
    return cleaned[:60].rstrip() + "…"