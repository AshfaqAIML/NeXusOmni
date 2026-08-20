"""Provider service: streams completions from an OpenAI-compatible upstream.

Upstream selection (highest priority first):

1. OmniRoute gateway  - OMNIROUTE_URL (+ OMNIROUTE_API_KEY) points at a running
                        OmniRoute instance. Its /v1/chat/completions gives full
                        access to the 341-provider ecosystem, auto fallback,
                        and quota-aware routing.
2. OpenRouter         - OPENROUTER_API_KEY (default when OmniRoute is absent).
3. Custom base URL    - LLM_BASE_URL + LLM_API_KEY (any OpenAI-compatible API).
4. Mock               - LLM_PROVIDER=mock or LLM_MOCK=1 streams a canned reply.
                        Used for tests and for trying the app with zero keys.

Free-Only policy: when `free_only=True` the fallback chain is restricted to
models classified as free (cost-per-token == 0) and paid models are skipped.
"""
from __future__ import annotations

import os
import time
from typing import AsyncGenerator, Dict, List, Optional

from dotenv import load_dotenv
from openai import AsyncOpenAI

from core.cost_engine import count_tokens, get_pricing, normalize_model_id

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

FALLBACK_MODELS = [
    "nvidia/nemotron-3-super-120b-a12b:free",
    "openai/gpt-oss-120b:free",
    "google/gemma-4-31b-it:free",
    "qwen/qwen3-next-80b-a3b-instruct:free",
    "nvidia/nemotron-nano-9b-v2:free",
]

# Free router defaults used when Moçambique/Mock or no key is configured.
MOCK_REPLY = (
    "Hello! I am your personal AI assistant. I am running in mock mode because no "
    "provider key is configured yet. Set OPENROUTER_API_KEY, OMNIROUTE_URL, or "
    "LLM_MOCK=0 in your backend environment to connect real models."
)


class CompletionResult:
    """Aggregates streaming output plus per-request usage metadata."""

    def __init__(self):
        self.chunks: List[str] = []
        self.model_used: Optional[str] = None
        self.provider_used: str = "unknown"
        self.prompt_tokens: int = 0
        self.completion_tokens: int = 0
        self.ttft_ms: Optional[float] = None
        self.total_ms: Optional[float] = None
        self.status: str = "ok"
        self.error: Optional[str] = None

    def text(self) -> str:
        return "".join(self.chunks)


class ModelProviderService:
    def __init__(self):
        self.primary_key: Optional[str] = None
        self.mock_mode = os.getenv("LLM_MOCK", "").strip().lower() in ("1", "true", "yes") or (
            os.getenv("LLM_PROVIDER", "").strip().lower() == "mock"
        )
        self.base_url = ""
        self.enabled = False
        self.last_result: Optional[CompletionResult] = None
        self.client: Optional[AsyncOpenAI] = None

        omni_base = os.getenv("OMNIROUTE_URL", "").strip().rstrip("/")
        omni_key = os.getenv("OMNIROUTE_API_KEY", "").strip()
        openai_base = os.getenv("LLM_BASE_URL", "").strip().rstrip("/")
        openai_key = os.getenv("LLM_API_KEY", "").strip() or os.getenv("OPENAI_API_KEY", "").strip()
        openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()

        if self.mock_mode:
            # Mock is opt-in; never fall into it accidentally.
            self.enabled = True
            self.provider_used = "mock"
            return

        if omni_base:
            self.client = AsyncOpenAI(api_key=omni_key or "omniroute-key", base_url=omni_base + "/v1")
            self.base_url = omni_base + "/v1"
            self.provider_used = "omniroute-gateway"
            self.enabled = True
            return

        if openai_base or openai_key:
            self.client = AsyncOpenAI(api_key=openai_key or "none", base_url=openai_base or "https://api.openai.com/v1")
            self.base_url = openai_base or "https://api.openai.com/v1"
            self.provider_used = "openrouter" if "openrouter" in (openai_base or "") else "openai-compatible"
            self.enabled = True
            return

        if openrouter_key:
            self.client = AsyncOpenAI(api_key=openrouter_key, base_url="https://openrouter.ai/api/v1")
            self.base_url = "https://openrouter.ai/api/v1"
            self.provider_used = "openrouter"
            self.enabled = True
            return

    # ------------------------------------------------------------------ #
    async def _choose_chain(self, model_id: str, free_only: bool) -> List[str]:
        requested = normalize_model_id(model_id)
        chain = [requested] + [m for m in FALLBACK_MODELS if m != requested]
        if free_only:
            chain = [m for m in chain if get_pricing(m) == (0.0, 0.0) or ":free" in m]
            # If the requested model is paid and free-only, drop it.
            if requested not in chain:
                chain.insert(0, next((m for m in FALLBACK_MODELS if get_pricing(m) == (0.0, 0.0)), self._first_free()))
        return chain or [self._first_free()]

    def _first_free(self) -> str:
        for m in FALLBACK_MODELS:
            if get_pricing(m) == (0.0, 0.0) or ":free" in m:
                return m
        return FALLBACK_MODELS[0]

    async def _try_completion(
        self,
        model_id: str,
        messages: List[Dict],
        result: CompletionResult,
        started: float,
    ) -> AsyncGenerator[str, None]:
        if self.mock_mode:
            for chunk in _split_text(MOCK_REPLY):
                if result.ttft_ms is None:
                    result.ttft_ms = round((time.perf_counter() - started) * 1000, 2)
                result.chunks.append(chunk)
                yield chunk
            return

        response = await self.client.chat.completions.create(
            model=model_id,
            messages=messages,
            stream=True,
            stream_options={"include_usage": True},
            temperature=0.7,
            max_tokens=4096,
        )

        first_token = True
        async for chunk in response:
            usage = getattr(chunk, "usage", None)
            if usage and getattr(usage, "prompt_tokens", None) is not None:
                result.prompt_tokens = usage.prompt_tokens
                result.completion_tokens = usage.completion_tokens
            choices = getattr(chunk, "choices", None)
            if not choices:
                continue
            delta = getattr(choices[0], "delta", None)
            if delta and getattr(delta, "content", None):
                if first_token:
                    result.ttft_ms = round((time.perf_counter() - started) * 1000, 2)
                    first_token = False
                result.chunks.append(delta.content)
                yield delta.content

    async def stream_completion(
        self,
        model_id: str,
        messages: List[Dict],
        free_only: bool = False,
    ) -> AsyncGenerator[str, None]:
        """Stream tokens, populating result metadata."""
        started = time.perf_counter()
        result = CompletionResult()
        result.status = "streaming"

        if not self.enabled:
            result.status = "disabled"
            result.error = "No provider configured (set OPENROUTER_API_KEY, OMNIROUTE_URL, LLM_BASE_URL, or LLM_MOCK=1)."
            self.last_result = result
            yield "[Backend not configured: set OPENROUTER_API_KEY, OMNIROUTE_URL or LLM_BASE_URL in the environment.]"
            return

        chain = await self._choose_chain(model_id, free_only)
        last_error = None
        for model in chain:
            result.model_used = model
            result.provider_used = self.provider_used
            try:
                async for chunk in self._try_completion(model, messages, result, started):
                    yield chunk
                if result.completion_tokens == 0:
                    result.completion_tokens = count_tokens(result.text())
                result.status = "ok"
                result.total_ms = round((time.perf_counter() - started) * 1000, 2)
                self.last_result = result
                return
            except Exception as exc:
                last_error = exc
                result.error = str(exc)
                continue

        result.status = "error"
        result.error = str(last_error)
        result.total_ms = round((time.perf_counter() - started) * 1000, 2)
        self.last_result = result
        yield f"[All available models failed. Last error: {last_error}]"

    async def complete_text(
        self,
        messages: List[Dict],
        model_id: Optional[str] = None,
        max_tokens: int = 1500,
    ) -> str:
        """Non-streaming completion used by agents and memory extraction."""
        buf: List[str] = []
        async for chunk in self.stream_completion(model_id or self._first_free(), messages):
            buf.append(chunk)
        return "".join(buf)


def _split_text(text: str, size: int = 24) -> List[str]:
    words = text.split(" ")
    chunks: List[str] = []
    for i in range(0, len(words), size):
        chunks.append(" ".join(words[i : i + size]))
    return chunks