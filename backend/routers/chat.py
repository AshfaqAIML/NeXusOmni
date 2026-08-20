"""/api/v1/chat routes — streaming SSE chat + conversation history."""
from __future__ import annotations

import json
from typing import Any, List

from fastapi import APIRouter, Depends, Header, HTTPException

from core import chats
from core.chat_pipeline import ChatPipeline, ChatRequest, streaming_response
from core.security import require_token

router = APIRouter(prefix="/api/v1", tags=["chat"])


@router.post("/chat/stream")
async def chat_stream(
    req: ChatRequest,
    x_user_id: str = Header(default="anonymous"),
    x_workspace_id: str = Header(default="default"),
    _: None = Depends(require_token),
):
    """Stream a chat completion. Returns an SSE stream with typed events."""
    return streaming_response(req, x_user_id, x_workspace_id)


@router.post("/chat")
async def chat(
    req: ChatRequest,
    x_user_id: str = Header(default="anonymous"),
    x_workspace_id: str = Header(default="default"),
    _: None = Depends(require_token),
):
    """Non-streaming chat completion (accumulates the stream and returns JSON)."""
    pipeline = ChatPipeline()
    result: dict[str, Any] = {}
    async for event in pipeline.stream_events(req, x_user_id, x_workspace_id):
        line = event.strip()
        if not line.startswith("data: "):
            continue
        payload = line[6:]
        if payload == "[DONE]":
            continue
        try:
            parsed = json.loads(payload)
        except Exception:
            continue
        if parsed.get("type") == "content":
            result.setdefault("content", "")
            result["content"] += parsed["text"]
        elif parsed.get("type") == "usage":
            result["usage"] = parsed
        elif parsed.get("type") == "routing":
            result["routing"] = {"model": parsed.get("model"), "reason": parsed.get("reason")}
        elif parsed.get("type") == "warning":
            result["warning"] = parsed.get("message")
        elif parsed.get("type") == "error":
            raise HTTPException(status_code=502, detail=parsed.get("message"))
    return result


@router.get("/chats")
async def list_chats(
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    return {"chats": chats.list_chats(x_user_id)}


@router.get("/chats/{chat_id}")
async def get_chat(
    chat_id: str,
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    meta = chats.get(chat_id, x_user_id)
    if meta is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    messages = chats.load(chat_id, x_user_id)
    return {"chat": meta, "messages": messages}


@router.delete("/chats/{chat_id}")
async def delete_chat(
    chat_id: str,
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    deleted = chats.delete(chat_id, x_user_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Chat not found")
    return {"status": "deleted"}


@router.delete("/chats")
async def delete_all_chats(
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    count = chats.delete_all(x_user_id)
    return {"status": "deleted", "count": count}