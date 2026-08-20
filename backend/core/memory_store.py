"""Conversational memory: retrieve relevant memories for a prompt, extract new
memories from conversations, list, delete, and export.

Storage is a per-user JSON blob by default. When QDRANT_URL is configured the
same records are mirrored to Qdrant for vector search.
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, Dict, List, Optional

from core import embeddings, store

MEMORY_KIND = "memory"


def _blob(user_id: str) -> dict:
    return store.ensure_blob(MEMORY_KIND, "all", [], user_id=user_id)


def _save(user_id: str, items: List[Dict]) -> None:
    store.save_json(f"{MEMORY_KIND}/all.json", items, user_id=user_id)


def _qdrant() -> Optional[Any]:
    url = _env("QDRANT_URL")
    if not url:
        return None
    try:
        from qdrant_client import QdrantClient

        return QdrantClient(url=url)
    except Exception:
        return None


def _env(key: str) -> str:
    import os

    return os.getenv(key, "").strip()


def list_memories(user_id: str, limit: int = 50) -> List[Dict]:
    items = _blob(user_id)
    items = sorted(items, key=lambda m: m.get("created_at", 0), reverse=True)
    return items[:limit]


async def retrieve(user_id: str, prompt: str, workspace_id: str = "default", top_k: int = 5) -> List[Dict]:
    items = _blob(user_id)
    if workspace_id and workspace_id != "default":
        items = [m for m in items if m.get("workspace_id", "default") == workspace_id]
    if not items:
        return []
    vec = await embeddings.embed(prompt)
    scored = []
    for m in items:
        m_vec = m.get("vector")
        if isinstance(m_vec, list):
            score = embeddings.cosine(vec, m_vec)
        else:
            score = 0.0
        kw = _keyword_score(prompt, str(m.get("memory_text", "")))
        if kw > score:
            score = kw
        scored.append((score, m))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [m for score, m in scored[:top_k] if score > 0.25]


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


async def add_memory(
    user_id: str,
    memory_text: str,
    workspace_id: str = "default",
    source_chat_id: str = "",
    importance: float = 0.7,
) -> Dict:
    vec = await embeddings.embed(memory_text)
    record = {
        "id": str(uuid.uuid4().hex[:16]),
        "user_id": user_id,
        "workspace_id": workspace_id,
        "memory_text": memory_text,
        "importance_score": importance,
        "source_chat_id": source_chat_id,
        "vector": vec,
        "created_at": time.time(),
        "last_accessed_at": time.time(),
    }
    items = _blob(user_id)
    items.append(record)
    _save(user_id, items)
    _mirror_upsert(user_id, record)
    return record


async def delete_memory(user_id: str, memory_id: str) -> bool:
    items = _blob(user_id)
    kept = [m for m in items if m.get("id") != memory_id]
    if len(kept) == len(items):
        return False
    _save(user_id, kept)
    _mirror_delete(user_id, memory_id)
    return True


async def delete_all(user_id: str) -> int:
    items = _blob(user_id)
    _save(user_id, [])
    _mirror_clear(user_id)
    return len(items)


def export(user_id: str) -> List[Dict]:
    return list_memories(user_id, limit=100000)


async def extract_from_conversation(
    user_id: str,
    messages: List[Dict],
    workspace_id: str = "default",
    chat_id: str = "",
    llm: Optional[Any] = None,
) -> List[Dict]:
    """Extract memorable facts using the configured LLM (or a heuristic
    fallback when no LLM is available)."""
    texts = [f"{m.get('role')}: {m.get('content','')}" for m in messages[-12:]]
    conversation = "\n".join(texts)
    memories: List[str] = []

    if llm is not None and getattr(llm, "enabled", False):
        prompt = (
            "Analyze the conversation below. Extract concise, factual memories "
            "that would be useful for future interactions (user preferences, "
            "project context, explicit instructions).\n\n"
            f"Conversation:\n{conversation}\n\n"
            'Return ONLY a JSON array of strings, e.g. ["User prefers Python.", '
            '"Project uses FastAPI."]. Return [] if nothing worth remembering.'
        )
        try:
            text = await llm.complete_text(prompt, max_tokens=600)
            parsed = _parse_json_array(text)
            memories = [str(m) for m in parsed[:8]]
        except Exception:
            memories = []

    if not memories:
        memories = _heuristic_extract(messages)

    created = []
    for mem in memories:
        record = await add_memory(
            user_id, mem, workspace_id=workspace_id, source_chat_id=chat_id, importance=0.7
        )
        created.append(record)
    return created


def _heuristic_extract(messages: List[Dict]) -> List[str]:
    """Rule-based memory extraction when no LLM is configured."""
    hints = []
    stable_phrases = [
        r"\bmy name is (\w+)",
        r"\bI (?:prefer|like|love|enjoy) ([^.,]+)",
        r"\bI (?:dislike|hate|don't like) ([^.,]+)",
        r"\bI work (?:on|with|at) ([^.,]+)",
        r"\bI (?:use|am using) ([A-Za-z0-9+_ ]+)",
        r"\bremember that ([^.,]+)",
        r"\bbased in ([^.,]+)",
        r"\bmy (?:favorite|favourite) ([A-Za-z]+) is ([^.,]+)",
    ]
    for msg in messages:
        if msg.get("role") != "user":
            continue
        content = str(msg.get("content", ""))
        for pat in stable_phrases:
            import re

            m = re.search(pat, content, re.IGNORECASE)
            if m and len(content) < 2000:
                fact = f"User: {m.group(0).strip()}"
                if fact not in hints:
                    hints.append(fact)
    return hints[:8]


def _parse_json_array(text: str) -> List[Any]:
    text = text.strip()
    start = text.find("[")
    end = text.rfind("]")
    if start >= 0 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except Exception:
            pass
    return []


def _mirror_upsert(user_id: str, record: Dict) -> None:
    q = _qdrant()
    if q is None:
        return
    try:
        q.upsert(
            collection_name="nexus_memory",
            points=[
                {
                    "id": record["id"],
                    "vector": record["vector"],
                    "payload": {
                        "user_id": user_id,
                        "workspace_id": record.get("workspace_id", "default"),
                        "memory_text": record["memory_text"],
                        "importance_score": record.get("importance_score", 0.7),
                    },
                }
            ],
        )
    except Exception:
        pass


def _mirror_delete(user_id: str, memory_id: str) -> None:
    q = _qdrant()
    if q is None:
        return
    try:
        q.delete(collection_name="nexus_memory", points_selector=[memory_id])
    except Exception:
        pass


def _mirror_clear(user_id: str) -> None:
    q = _qdrant()
    if q is None:
        return
    try:
        q.delete(
            collection_name="nexus_memory",
            points_selector={
                "filter": {"must": [{"key": "user_id", "match": {"value": user_id}}]}
            },
        )
    except Exception:
        pass