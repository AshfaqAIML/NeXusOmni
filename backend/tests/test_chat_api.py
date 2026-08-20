import pytest
from httpx import AsyncClient, ASGITransport
from unittest.mock import AsyncMock, patch
import json
from main import app


@pytest.mark.asyncio
@patch("core.provider_service.ModelProviderService.stream_completion")
async def test_stream_chat_endpoint(mock_llm_stream):
    # Mock the LLM stream (yields a few chunks as plain strings)
    async def mock_stream(*args, **kwargs):
        yield "Hello "
        yield "from "
        yield "Nexus AI."

    mock_llm_stream.return_value = mock_stream()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/messages/stream",
            json={"chat_id": "123e4567-e89b-12d3-a456-426614174000", "content": "Hi"},
            headers={"X-User-Id": "user-123", "X-Workspace-Id": "ws-123"}
        )

    assert response.status_code == 200
    assert "text/event-stream" in response.headers["content-type"]
    assert "X-Nexus-Request-Id" in response.headers

    response_text = response.text
    assert "Hello " in response_text
    assert "Nexus AI." in response_text
    assert "data: [DONE]" in response_text

    # Verify RTK stats were emitted
    assert '"type":"rtk_stats"' in response_text

    # Parse the usage event
    usage_found = None
    for line in response_text.splitlines():
        if not line.startswith("data: "):
            continue
        payload = line[6:]
        if payload == "[DONE]":
            continue
        try:
            parsed = json.loads(payload)
        except Exception:
            continue
        if parsed.get("type") == "usage":
            usage_found = parsed
            break

    assert usage_found is not None
    assert usage_found["request_id"]
    assert "model" in usage_found
    assert "estimated_cost_usd" in usage_found
    assert "total_ms" in usage_found
