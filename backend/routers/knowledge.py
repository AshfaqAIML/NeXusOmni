"""/api/v1/knowledge — knowledge base (list, upload, retrieve, delete, rebuild)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel

from core import knowledge_store
from core.security import require_token

router = APIRouter(prefix="/api/v1", tags=["knowledge"])

MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB


class RetrieveRequest(BaseModel):
    query: str
    workspace_id: str = "default"
    top_k: int = 5


@router.get("/knowledge")
async def list_documents(
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    return {"documents": knowledge_store.list_documents(x_user_id)}


@router.post("/knowledge/upload")
async def upload_document(
    file: UploadFile = File(...),
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 20MB)")
    try:
        doc = await knowledge_store.add_document(
            x_user_id,
            file.filename or "document",
            raw,
            workspace_id="default",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "indexed", "document": doc}


@router.post("/knowledge/retrieve")
async def retrieve(
    payload: RetrieveRequest,
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    contexts = await knowledge_store.retrieve(
        x_user_id,
        payload.query,
        workspace_id=payload.workspace_id,
        top_k=payload.top_k,
    )
    return {"contexts": contexts}


@router.delete("/knowledge/{document_id}")
async def delete_document(
    document_id: str,
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    removed = await knowledge_store.delete_document(x_user_id, document_id)
    if removed == 0:
        raise HTTPException(status_code=404, detail="Document not found")
    return {"status": "deleted", "chunks_removed": removed}


@router.post("/knowledge/rebuild")
async def rebuild_index(
    x_user_id: str = Header(default="anonymous"),
    _: None = Depends(require_token),
):
    rebuilt = await knowledge_store.rebuild(x_user_id)
    return {"status": "ok", "chunks_rebuilt": rebuilt}