"""/api/v1/usage — usage telemetry and cost protection dashboard data."""
from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, Header, Query

from core import usage as usage_store
from core.security import require_token

router = APIRouter(prefix="/api/v1", tags=["usage"])


@router.get("/usage")
async def usage(
    days: int = Query(30, ge=1, le=365),
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    return usage_store.summary(x_user_id, days=days)


@router.get("/usage/records")
async def usage_records(
    limit: int = Query(100, le=1000),
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    return {"records": _ledger_records(x_user_id, limit)}


def _ledger_records(user_id: str, limit: int) -> list:
    from core import store

    return store.ensure_blob("usage", "ledger", [], user_id=user_id)[-limit:][::-1]