"""NeXusOmni unified backend — FastAPI.

One deployable service combining the NeXus AI intelligence layer:
RTK compression, smart routing, provider service with fallback, memory,
knowledge (RAG), agents, usage telemetry, and a versioned /api/v1 surface.

Legacy NeXus endpoints (/health, /api/keys, /api/models/local, /messages/stream)
are preserved for backward compatibility.
"""
from __future__ import annotations

import os
import time
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from core import database
from core.chat_pipeline import ChatPipeline, ChatRequest, streaming_response
from core.security import cors_allow_credentials, cors_origins, require_token
from routers import agents, catalog, chat, knowledge, memory, usage

app = FastAPI(
    title="NeXusOmni Backend",
    version="1.0.0",
    description="Unified personal AI platform backend: RTK, smart routing, memory, RAG, agents.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_credentials=cors_allow_credentials(),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Versioned API surface
app.include_router(catalog.router)
app.include_router(chat.router)
app.include_router(memory.router)
app.include_router(knowledge.router)
app.include_router(agents.router)
app.include_router(usage.router)


@app.on_event("startup")
async def on_startup():
    await database.init_db()


# ---------------------------------------------------------------------------
# Legacy / unfurled endpoints (kept for backward compatibility)
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    return {"status": "ok", "service": "nexus-backend", "version": "1.0.0", "time": time.time()}


@app.post("/messages/stream")
async def legacy_chat_stream(
    msg: ChatRequest,
    x_user_id: str = Header(default="anonymous"),
    x_workspace_id: str = Header(default="default"),
):
    # Legacy endpoint: no token enforcement (same-origin / Gateway use).
    return streaming_response(msg, x_user_id, x_workspace_id)


class ApiKeyCreate(BaseModel):
    provider: str
    name: str = ""
    api_key: str


@app.get("/api/keys")
async def list_keys(x_user_id: str = Header(default="anonymous")):
    keys = await database.list_api_keys(x_user_id)
    return keys


@app.post("/api/keys")
async def create_key(payload: ApiKeyCreate, x_user_id: str = Header(default="anonymous")):
    if not payload.api_key.strip():
        raise HTTPException(status_code=400, detail="API key is required")
    key = await database.save_api_key(
        user_id=x_user_id,
        provider=payload.provider,
        name=payload.name or payload.provider,
        raw_key=payload.api_key,
    )
    if key is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    return key


@app.delete("/api/keys/{key_id}")
async def delete_key(key_id: int, x_user_id: str = Header(default="anonymous")):
    deleted = await database.delete_api_key(x_user_id, key_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Key not found")
    return {"status": "deleted"}


OLLAMA_BASE = "http://localhost:11434"


@app.get("/api/models/local")
async def local_models():
    import httpx

    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(f"{OLLAMA_BASE}/api/tags")
            resp.raise_for_status()
            data = resp.json()
        return {
            "ollama_running": True,
            "models": [
                {"name": m.get("name"), "size_gb": round((m.get("size") or 0) / 1e9, 2)}
                for m in data.get("models", [])
            ],
        }
    except Exception:
        return {"ollama_running": False, "models": []}


@app.post("/api/models/local/pull")
async def pull_local_model(payload: dict):
    model = (payload.get("model") or "").strip()
    if not model:
        raise HTTPException(status_code=400, detail="model is required")
    import httpx

    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.post(f"{OLLAMA_BASE}/api/pull", json={"name": model, "stream": False})
            resp.raise_for_status()
            return {"status": "ok", "model": model}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Ollama pull failed: {exc}")


@app.delete("/api/models/local/{model_name}")
async def delete_local_model(model_name: str):
    import httpx

    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.delete(f"{OLLAMA_BASE}/api/delete", params={"name": model_name})
            resp.raise_for_status()
            return {"status": "deleted", "model": model_name}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Ollama delete failed: {exc}")