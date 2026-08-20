"""Model/provider catalog, health, and stats routes.

The catalog is dynamically merged from the NeXus registry and the live
OmniRoute gateway (/v1/models) when OMNIROUTE_URL is configured. Free-tier
numbers reflect current provider terms, not permanent guarantees.
"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends

from core import catalog
from core.security import require_token

router = APIRouter(prefix="/api/v1", tags=["catalog"])


@router.get("/health")
async def health():
    return {"status": "ok", "service": "nexus-backend", "time": time.time()}


@router.get("/models")
async def models(_: None = Depends(require_token)):
    items = await catalog.merged_models()
    return {"data": items, "count": len(items), "generated_at": time.time()}


@router.get("/providers")
async def providers(_: None = Depends(require_token)):
    items = await catalog.merged_providers()
    return {"data": items, "count": len(items), "generated_at": time.time()}


@router.get("/catalog/stats")
async def catalog_stats(_: None = Depends(require_token)):
    return await catalog.stats()


@router.get("/catalog/free")
async def free_models(_: None = Depends(require_token)):
    pool = await catalog.get_free_pool()
    return {"data": pool, "count": len(pool), **await catalog.stats()}