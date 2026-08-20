"""Local knowledge base (RAG) with zero-config operation.

Uploaded documents are extracted to text, chunked, and stored per user.
When an embedding API is configured, retrieval is vector-based; otherwise a
deterministic local vector + keyword scoring is used. Qdrant is optional.
"""
from __future__ import annotations

import time
import uuid
from typing import Any, Dict, List, Optional

from core import documents, embeddings, store

KNOWLEDGE_KIND = "knowledge"
RAW_KIND = "raw"


def _env(key: str) -> str:
    import os

    return os.getenv(key, "").strip()


def _qdrant() -> Optional[Any]:
    url = _env("QDRANT_URL")
    if not url:
        return None
    try:
        from qdrant_client import QdrantClient

        return QdrantClient(url=url)
    except Exception:
        return None


def _index_blob(user_id: str) -> list:
    return store.ensure_blob(KNOWLEDGE_KIND, "index", [], user_id=user_id)


def _save_index(user_id: str, index: list) -> None:
    store.save_json(f"{KNOWLEDGE_KIND}/index.json", index, user_id=user_id)


def list_documents(user_id: str) -> List[Dict]:
    index = _index_blob(user_id)
    docs: Dict[str, Dict] = {}
    for entry in index:
        doc = docs.setdefault(
            entry["document_id"],
            {
                "id": entry["document_id"],
                "filename": entry["filename"],
                "source_type": entry.get("source_type", "file"),
                "chunks": 0,
                "created_at": entry.get("created_at", 0),
                "characters": 0,
            },
        )
        doc["chunks"] += 1
        doc["characters"] += len(entry.get("chunk_text", ""))
    return sorted(docs.values(), key=lambda d: d.get("created_at", 0), reverse=True)


def _store_blob(user_id: str) -> list:
    return store.ensure_blob(KNOWLEDGE_KIND, "index", [], user_id=user_id)


async def add_document(
    user_id: str,
    filename: str,
    raw: bytes,
    workspace_id: str = "default",
    chunk_size: int = 1200,
    overlap: int = 150,
) -> Dict:
    text = documents.extract_text(filename, raw)
    doc_id = str(uuid.uuid4().hex[:16])
    store.write_upload_blob(RAW_KIND, doc_id, raw, user_id=user_id)

    chunks = documents.chunk_text(text, chunk_size=chunk_size, overlap=overlap)
    index = _store_blob(user_id)
    entries = []
    for i, chunk in enumerate(chunks):
        vec = await embeddings.embed(chunk)
        entry = {
            "document_id": doc_id,
            "workspace_id": workspace_id,
            "filename": filename,
            "source_type": "file",
            "chunk_index": i,
            "chunk_text": chunk,
            "vector": vec,
            "metadata": {"file_name": filename, "chunk": i},
            "created_at": time.time(),
        }
        index.append(entry)
        entries.append(entry)
    _save_index(user_id, index)
    _mirror_upsert_batch(user_id, entries)
    return {
        "id": doc_id,
        "filename": filename,
        "chunks": len(chunks),
        "characters": len(text),
    }


async def delete_document(user_id: str, document_id: str) -> int:
    index = _store_blob(user_id)
    kept = [e for e in index if e.get("document_id") != document_id]
    removed = len(index) - len(kept)
    if removed == 0:
        return 0
    _save_index(user_id, kept)
    store.delete_path(f"{RAW_KIND}/{document_id}", user_id=user_id)
    _mirror_delete_doc(user_id, document_id)
    return removed


async def rebuild(user_id: str) -> int:
    """Re-embed every stored chunk (e.g. after changing the embedding model)."""
    index = _store_blob(user_id)
    rebuilt = 0
    for entry in index:
        entry["vector"] = await embeddings.embed(entry.get("chunk_text", ""))
        rebuilt += 1
    _save_index(user_id, index)
    return rebuilt


async def retrieve(user_id: str, query: str, workspace_id: str = "default", top_k: int = 5) -> List[Dict]:
    index = _store_blob(user_id)
    if workspace_id and workspace_id != "default":
        index = [e for e in index if e.get("workspace_id", "default") == workspace_id]
    if not index:
        return []
    vec = await embeddings.embed(query)
    scored = []
    for entry in index:
        vec_score = embeddings.cosine(vec, entry.get("vector", []))
        kw_score = _keyword_score(query, entry.get("chunk_text", ""))
        score = max(vec_score, kw_score)
        scored.append((score, entry))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    results = []
    for score, entry in scored[:top_k]:
        if score > 0.15:
            results.append(
                {
                    "text": entry.get("chunk_text", ""),
                    "source": entry.get("filename", "Unknown"),
                    "score": round(score, 4),
                    "document_id": entry.get("document_id", ""),
                }
            )
    return results


def _tokenize(text: str) -> set:
    import re as _re

    words = _re.findall(r"[a-z0-9]+", text.lower())
    out = set()
    for w in words:
        if len(w) <= 2:
            continue
        if w.endswith("ing") and len(w) > 5:
            w = w[:-3]
        elif w.endswith("es") and len(w) > 4:
            w = w[:-2]
        elif w.endswith("s") and len(w) > 3:
            w = w[:-1]
        out.add(w)
    return out


def _keyword_score(query: str, text: str) -> float:
    q_tokens = _tokenize(query)
    t_tokens = _tokenize(text)
    if not q_tokens:
        return 0.0
    hit = len(q_tokens & t_tokens)
    return hit / max(len(q_tokens), 1)


def _mirror_upsert_batch(user_id: str, entries: List[Dict]) -> None:
    q = _qdrant()
    if q is None:
        return
    try:
        points = [
            {
                "id": f"{e['document_id']}-{e['chunk_index']}",
                "vector": e["vector"],
                "payload": {
                    "document_id": e["document_id"],
                    "workspace_id": e.get("workspace_id", "default"),
                    "chunk_text": e["chunk_text"],
                    "chunk_index": e["chunk_index"],
                    "source_type": "file",
                    "metadata": e.get("metadata", {}),
                },
            }
            for e in entries
        ]
        q.upsert(collection_name="nexus_knowledge_chunks", points=points)
    except Exception:
        pass


def _mirror_delete_doc(user_id: str, document_id: str) -> None:
    q = _qdrant()
    if q is None:
        return
    try:
        q.delete(
            collection_name="nexus_knowledge_chunks",
            points_selector={
                "filter": {"must": [{"key": "document_id", "match": {"value": document_id}}]}
            },
        )
    except Exception:
        pass