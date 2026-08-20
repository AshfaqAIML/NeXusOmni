"""Optional Postgres persistence for the chat service.

Everything here is optional: when DATABASE_URL is absent, the service runs
entirely on the JSON-file store (core.store) so zero-setup deployments work.
This module also fixes the original duplicate `api_keys` DDL.

The original service created the `api_keys` table twice with conflicting
definitions (the second lacked `last_used_at`), which broke INSERT ...
RETURNING on fresh databases. This version defines the table once.
"""
from __future__ import annotations

import base64
import hashlib
import os
from typing import Dict, List, Optional

from cryptography.fernet import Fernet
from dotenv import load_dotenv
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

DATABASE_URL = os.getenv("DATABASE_URL")

engine: Optional[AsyncEngine] = None

if DATABASE_URL:
    url = DATABASE_URL
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+asyncpg://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    url = url.split("?")[0]
    engine = create_async_engine(url, pool_pre_ping=True)

SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_messages (
    id SERIAL PRIMARY KEY,
    chat_id TEXT NOT NULL,
    user_id TEXT NOT NULL DEFAULT 'anonymous',
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_chat_messages_chat_id ON chat_messages (chat_id, id);

CREATE TABLE IF NOT EXISTS api_keys (
    id SERIAL PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'anonymous',
    provider TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    encrypted_key TEXT NOT NULL,
    key_preview TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_api_keys_user_id ON api_keys (user_id);
"""


async def init_db() -> None:
    if engine is None:
        return
    async with engine.begin() as conn:
        await conn.execute(text(SCHEMA))


def enabled() -> bool:
    return engine is not None


async def load_history(chat_id: str, user_id: str = "anonymous", limit: int = 20) -> List[Dict]:
    if engine is None:
        return []
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT role, content FROM chat_messages "
                "WHERE chat_id = :cid AND user_id = :uid ORDER BY id DESC LIMIT :lim"
            ),
            {"cid": chat_id, "uid": user_id, "lim": limit},
        )
        rows = result.fetchall()
    messages = [{"role": r[0], "content": r[1]} for r in rows]
    messages.reverse()
    return messages


async def save_message(chat_id: str, role: str, content: str, user_id: str = "anonymous") -> None:
    if engine is None or not content:
        return
    async with engine.connect() as conn:
        await conn.execute(
            text(
                "INSERT INTO chat_messages (chat_id, user_id, role, content) "
                "VALUES (:cid, :uid, :role, :content)"
            ),
            {"cid": chat_id, "uid": user_id, "role": role, "content": content},
        )
        await conn.commit()


def _fernet() -> Optional[Fernet]:
    secret = os.getenv("KEY_ENCRYPTION_SECRET")
    if not secret:
        return None
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())
    return Fernet(key)


def encrypt_key(raw: str) -> str:
    f = _fernet()
    if f is None:
        raise RuntimeError("KEY_ENCRYPTION_SECRET is not set")
    return f.encrypt(raw.encode()).decode()


def key_preview(raw: str) -> str:
    if len(raw) <= 3:
        return raw
    if len(raw) <= 12:
        return raw[:3] + "..."
    return raw[:6] + "..." + raw[-4:]


async def save_api_key(user_id: str, provider: str, name: str, raw_key: str) -> Optional[Dict]:
    if engine is None:
        return None
    encrypted = encrypt_key(raw_key)
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "INSERT INTO api_keys (user_id, provider, name, encrypted_key, key_preview) "
                "VALUES (:uid, :provider, :name, :enc, :prev) "
                "RETURNING id, provider, name, key_preview, created_at, last_used_at"
            ),
            {"uid": user_id, "provider": provider, "name": name,
             "enc": encrypted, "prev": key_preview(raw_key)},
        )
        row = result.fetchone()
        await conn.commit()
    if row is None:
        return None
    return {
        "id": str(row[0]),
        "provider": row[1],
        "name": row[2],
        "keyPreview": row[3],
        "status": "active",
        "usage": "$0.00",
        "lastUsed": row[5].isoformat() if row[5] else "Never",
    }


async def list_api_keys(user_id: str) -> List[Dict]:
    if engine is None:
        return []
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT id, provider, name, key_preview, created_at, last_used_at "
                "FROM api_keys WHERE user_id = :uid ORDER BY created_at DESC"
            ),
            {"uid": user_id},
        )
        rows = result.fetchall()
    return [
        {
            "id": str(r[0]),
            "provider": r[1],
            "name": r[2],
            "keyPreview": r[3],
            "status": "active",
            "usage": "$0.00",
            "lastUsed": r[5].isoformat() if r[5] else "Never",
        }
        for r in rows
    ]


async def delete_api_key(user_id: str, key_id: int) -> bool:
    if engine is None:
        return False
    async with engine.connect() as conn:
        result = await conn.execute(
            text("DELETE FROM api_keys WHERE id = :id AND user_id = :uid"),
            {"id": key_id, "uid": user_id},
        )
        await conn.commit()
    return result.rowcount > 0