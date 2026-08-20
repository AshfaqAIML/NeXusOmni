"""Pluggable embeddings: OpenAI-compatible endpoint when configured, else a
deterministic local hashing fallback so RAG works with zero configuration.

Configure EMBED_BASE_URL/EMBED_API_KEY/EMBED_MODEL to point at any
OpenAI-compatible embeddings endpoint. Without them the local fallback is
used and retrieval falls back to keyword scoring.
"""
from __future__ import annotations

import hashlib
import math
import os
from typing import List, Optional

_is_openai: Optional[bool] = None
_client = None


def embedding_model() -> str:
    return os.getenv("EMBED_MODEL", "text-embedding-3-small")


def configured() -> bool:
    return bool(os.getenv("OPENAI_API_KEY") or os.getenv("EMBED_API_KEY") or os.getenv("EMBED_BASE_URL"))


def _client_impl():
    global _client, _is_openai
    from openai import AsyncOpenAI

    if _client is None:
        base = os.getenv("EMBED_BASE_URL", "")
        key = os.getenv("EMBED_API_KEY", "") or os.getenv("OPENAI_API_KEY", "")
        _client = AsyncOpenAI(api_key=key, base_url=base or None)
    _is_openai = True
    return _client


async def embed(text: str) -> List[float]:
    """Embed a single text. Local fallback if no API configured."""
    if not configured():
        return _local_vector(text)
    client = _client_impl()
    resp = await client.embeddings.create(model=embedding_model(), input=[text])
    return list(resp.data[0].embedding)


async def embed_batch(texts: List[str]) -> List[List[float]]:
    if not configured() or not texts:
        return [_local_vector(t) for t in texts]
    client = _client_impl()
    resp = await client.embeddings.create(model=embedding_model(), input=texts)
    return [list(d.embedding) for d in resp.data]


def _local_vector(text: str, dim: int = 96) -> List[float]:
    """Deterministic bag-of-tokens vector (hashing trick) for keyword RAG."""
    vec = [0.0] * dim
    tokens = (t.lower() for t in text.split())
    for tok in tokens:
        if not tok:
            continue
        h = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=8).digest(), "big")
        idx = h % dim
        sign = 1.0 if (h >> 63) & 1 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def cosine(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)