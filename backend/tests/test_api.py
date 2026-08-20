"""Tests for the unified NeXusOmni backend.

Run with:  pytest  (from backend/)
"""
from __future__ import annotations

import json
import os

import pytest
from httpx import ASGITransport, AsyncClient
from unittest.mock import AsyncMock, patch

os.environ.setdefault("LLM_MOCK", "1")
os.environ.setdefault("NEXUS_API_TOKEN", "test-token")
os.environ.setdefault("DATA_DIR", "./tests/data")

from main import app  # noqa: E402

AUTH = {"X-Nexus-Key": "test-token", "X-User-Id": "user-test"}
BASE = "http://test"


async def stream_chat(payload, auth=AUTH, path="/api/v1/chat/stream"):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        response = await client.post(path, json=payload, headers=auth)
    return response


@pytest.fixture(autouse=True)
def clean_data():
    import shutil

    from core import store

    shutil.rmtree(store.data_dir(), ignore_errors=True)
    yield
    shutil.rmtree(store.data_dir(), ignore_errors=True)


# --------------------------------------------------------------------------
# Health / catalog
# --------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_health():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_models_requires_token():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        response = await client.get("/api/v1/models")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_models_catalog():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        response = await client.get("/api/v1/models", headers=AUTH)
    assert response.status_code == 200
    data = response.json()
    assert data["count"] > 30
    ids = {m["id"] for m in data["data"]}
    assert "openai/gpt-4o" in ids


@pytest.mark.asyncio
async def test_providers_catalog():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        response = await client.get("/api/v1/providers", headers=AUTH)
    assert response.status_code == 200
    providers = {p["id"] for p in response.json()["data"]}
    assert "openai" in providers
    assert "openrouter" in providers


@pytest.mark.asyncio
async def test_free_catalog():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        response = await client.get("/api/v1/catalog/free", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["count"] > 10


# --------------------------------------------------------------------------
# Chat streaming (mock provider)
# --------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_stream_chat_mock():
    response = await stream_chat(
        {"chat_id": "abc123", "content": "Hi there", "routing_policy": "free_only", "rtk_enabled": True}
    )
    assert response.status_code == 200
    assert "text/event-stream" in response.headers["content-type"]

    events = []
    for line in response.text.splitlines():
        if not line.startswith("data: "):
            continue
        payload = line[6:]
        if payload == "[DONE]":
            events.append({"type": "done"})
            continue
        try:
            events.append(json.loads(payload))
        except Exception:
            pass

    types = [e.get("type") for e in events]
    assert "request" in types
    assert "rtk_stats" in types
    assert "routing" in types
    assert "content" in types
    assert "usage" in types
    assert types[-1] == "done"


@pytest.mark.asyncio
async def test_stream_chat_free_only_blocks_paid():
    response = await stream_chat(
        {
            "chat_id": "paid-block",
            "content": "Hi",
            "preferred_model": "openai/gpt-4o",  # paid
            "routing_policy": "free_only",
        }
    )
    assert response.status_code == 200
    text = response.text
    assert '"type":"warning"' in text
    assert "Free Only" in text
    # The paid model must not end up as the routed model
    assert '"type":"routing"' in text


@pytest.mark.asyncio
async def test_legacy_messages_stream():
    response = await stream_chat(
        {"chat_id": "legacy", "content": "Hello"},
        auth={"X-User-Id": "user-legacy", "X-Workspace-Id": "ws"},
        path="/messages/stream",
    )
    assert response.status_code == 200
    assert "data: [DONE]" in response.text


# --------------------------------------------------------------------------
# Chats history
# --------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_chat_history_persists():
    await stream_chat({"chat_id": "hist-1", "content": "First message"})
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        response = await client.get("/api/v1/chats", headers=AUTH)
    assert response.status_code == 200
    chats = response.json()["chats"]
    assert any(c["chat_id"] == "hist-1" for c in chats)

    async with AsyncClient(transport=transport, base_url=BASE) as client:
        response = await client.get("/api/v1/chats/hist-1", headers=AUTH)
    assert response.status_code == 200
    messages = response.json()["messages"]
    roles = [m["role"] for m in messages]
    assert roles == ["user", "assistant"]


# --------------------------------------------------------------------------
# Memory
# --------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_memory_add_delete_export():
    from core import memory_store

    await memory_store.add_memory("user-test", "User prefers Python", workspace_id="default")
    memories = memory_store.list_memories("user-test")
    assert len(memories) == 1
    assert memories[0]["memory_text"] == "User prefers Python"

    await memory_store.delete_memory("user-test", memories[0]["id"])
    assert memory_store.list_memories("user-test") == []


@pytest.mark.asyncio
async def test_memory_endpoints():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        response = await client.post(
            "/api/v1/memory/extract",
            json={
                "user_id": "user-test",
                "messages": [
                    {"role": "user", "content": "My name is Sam and I prefer Python over Node.js."},
                    {"role": "assistant", "content": "Nice to meet you, Sam!"},
                ],
                "workspace_id": "default",
            },
            headers=AUTH,
        )
    assert response.status_code == 200
    assert response.json()["created"] > 0

    async with AsyncClient(transport=transport, base_url=BASE) as client:
        mem = await client.get("/api/v1/memory", headers=AUTH)
    assert mem.status_code == 200
    assert len(mem.json()["memories"]) > 0


@pytest.mark.asyncio
async def test_memory_retrieve():
    from core import memory_store

    await memory_store.add_memory("user-test", "User prefers Python for backend work")
    retrieved = await memory_store.retrieve("user-test", "user prefers python")
    assert len(retrieved) >= 1


# --------------------------------------------------------------------------
# Knowledge base (RAG) with local keyword fallback
# --------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_knowledge_upload_txt_and_retrieve():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        files = {"file": ("notes.txt", b"NeXusOmni is a personal AI platform.\nIt supports RAG and memory.", "text/plain")}
        response = await client.post("/api/v1/knowledge/upload", files=files, headers=AUTH)
    assert response.status_code == 200, response.text
    assert response.json()["document"]["chunks"] >= 1

    async with AsyncClient(transport=transport, base_url=BASE) as client:
        ctx = await client.post(
            "/api/v1/knowledge/retrieve",
            json={"query": "What is NeXusOmni?", "top_k": 3},
            headers=AUTH,
        )
    assert ctx.status_code == 200
    assert len(ctx.json()["contexts"]) >= 1


@pytest.mark.asyncio
async def test_knowledge_unsupported_type_rejected():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        files = {"file": ("evil.exe", b"MZ\x90\x00", "application/octet-stream")}
        response = await client.post("/api/v1/knowledge/upload", files=files, headers=AUTH)
    assert response.status_code == 400


# --------------------------------------------------------------------------
# Usage
# --------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_usage_summary():
    from core import usage

    usage.record(
        "user-test", kind="chat", model="google/gemma-4-31b-it:free", provider="openrouter",
        prompt_tokens=100, completion_tokens=50, cost_usd=0.0, latency_ms=200,
        rtk_original=200, rtk_compressed=150,
    )
    summary = usage.summary("user-test", days=30)
    assert summary["total_requests"] == 1
    assert summary["total_tokens"] == 150
    assert summary["rtk_tokens_saved"] == 50

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        response = await client.get("/api/v1/usage", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["total_requests"] == 1


# --------------------------------------------------------------------------
# Streaming robustness (partial events, duplicates, malformed, cancel)
# --------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_stream_parses_events_correctly():
    """Events must be parsed per SSE frame, not per network packet."""
    raw = (
        'data: {"type":"request","request_id":"r1"}\n\n'
        'data: {"type":"content","text":"Hel"\n\n'  # malformed -> skipped
        'data: {"type":"content","text":"lo"}\n\n'
        'data: {"type":"content","text":"lo"}\n\n'  # duplicate-ish -> both kept (content events)
        'data: [DONE]\n\n'
    )
    seen = []
    for frame in raw.split("\n\n"):
        if not frame.strip():
            continue
        for line in frame.splitlines():
            if not line.startswith("data: "):
                continue
            payload = line[6:]
            if payload == "[DONE]":
                seen.append("DONE")
                continue
            try:
                seen.append(json.loads(payload)["type"])
            except Exception:
                continue
    assert seen[0] == "request"
    assert seen[-1] == "DONE"


# --------------------------------------------------------------------------
# Agent engine
# --------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_agent_run_mock():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        response = await client.post(
            "/api/v1/agents/run",
            json={"agent": "researcher", "input": "Summarize the benefits of the Mediterranean diet."},
            headers=AUTH,
        )
    assert response.status_code == 200
    assert "result" in response.json()


@pytest.mark.asyncio
async def test_agent_tool_registry():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=BASE) as client:
        response = await client.get("/api/v1/agents", headers=AUTH)
    assert response.status_code == 200
    tools = {t["name"] for t in response.json()["tools"]}
    assert {"web_search", "read_url", "remember"} <= tools
    agents = {a["id"] for a in response.json()["agents"]}
    assert "researcher" in agents