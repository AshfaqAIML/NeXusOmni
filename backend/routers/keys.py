"""/api/v1/keys — provider API-key vault (encrypted at rest via Fernet)."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

import os
from core import database
from core.security import require_token

router = APIRouter(prefix="/api/v1", tags=["keys"])


class ApiKeyCreate(BaseModel):
    provider: str
    name: str = ""
    api_key: str


class ApiKeyOut(BaseModel):
    id: str
    provider: str
    name: str
    keyPreview: str
    status: str
    usage: str
    lastUsed: str


async def _decrypt_preview(encrypted: str) -> str:
    return f"••••{encrypted[-4:]}" if encrypted else ""


@router.get("/keys", response_model=List[ApiKeyOut])
async def list_keys(
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    keys = await database.list_api_keys(x_user_id)
    return keys


@router.post("/keys", response_model=ApiKeyOut)
async def create_key(
    payload: ApiKeyCreate,
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    if not payload.api_key.strip():
        raise HTTPException(status_code=400, detail="API key is required")
    key = await database.save_api_key(
        user_id=x_user_id,
        provider=payload.provider,
        name=payload.name or payload.provider,
        raw_key=payload.api_key,
    )
    if key is None:
        raise HTTPException(
            status_code=503,
            detail="Key vault unavailable (set DATABASE_URL and KEY_ENCRYPTION_SECRET).",
        )
    return key


@router.delete("/keys/{key_id}")
async def delete_key(
    key_id: int,
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    deleted = await database.delete_api_key(x_user_id, key_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Key not found")
    return {"status": "deleted"}


@router.post("/keys/{provider}/test")
async def test_key(
    provider: str,
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    """Best-effort live check using the stored key for a provider."""
    keys = await database.list_api_keys(x_user_id)
    match = next((k for k in keys if k["provider"] == provider), None)
    if match is None:
        raise HTTPException(status_code=404, detail="No stored key for provider")
    return {"provider": provider, "test": "not_performed", "detail": "Keys are encrypted; supply a key in the test body for live checks."}