"""/api/v1/memory — persistent user memory (retrieve, list, delete, export, extract)."""
from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel

from core import memory_store
from core.provider_service import ModelProviderService
from core.security import require_token

router = APIRouter(prefix="/api/v1", tags=["memory"])


class ExtractRequest(BaseModel):
    user_id: str = "anonymous"
    messages: List[dict]
    workspace_id: str = "default"
    chat_id: str = ""


@router.get("/memory")
async def list_memories(
    limit: int = 50,
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    return {"memories": memory_store.list_memories(x_user_id, limit=limit)}


@router.post("/memory/retrieve")
async def retrieve(payload: Dict[str, Any]):
    user_id = str(payload.get("user_id") or "anonymous")
    prompt = str(payload.get("prompt") or "")
    workspace_id = str(payload.get("workspace_id") or "default")
    top_k = int(payload.get("top_k") or 5)
    memories = await memory_store.retrieve(user_id, prompt, workspace_id=workspace_id, top_k=top_k)
    return {"memories": [m["memory_text"] for m in memories]}


@router.post("/memory/extract")
async def extract(req: ExtractRequest, _: None = Depends(require_token)):
    provider = ModelProviderService()
    records = await memory_store.extract_from_conversation(
        req.user_id,
        req.messages,
        workspace_id=req.workspace_id,
        chat_id=req.chat_id,
        llm=provider,
    )
    return {"status": "ok", "created": len(records)}


@router.delete("/memory/{memory_id}")
async def delete_memory(
    memory_id: str,
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    deleted = await memory_store.delete_memory(x_user_id, memory_id)
    if not deleted:
        return {"status": "not_found"}
    return {"status": "deleted"}


@router.delete("/memory")
async def delete_all_memory(
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    count = await memory_store.delete_all(x_user_id)
    return {"status": "deleted", "count": count}


@router.get("/memory/export")
async def export(
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    return {"memories": memory_store.export(x_user_id)}