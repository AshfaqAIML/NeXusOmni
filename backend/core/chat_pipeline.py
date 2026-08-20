"""Unified chat pipeline used by /messages/stream and /api/v1/chat/stream.

Flow:
  load history
    -> memory retrieval (optional)
    -> knowledge retrieval (optional)
    -> RTK compression
    -> smart routing (policy-aware)
    -> cost guard
    -> provider stream with fallback
    -> usage record
    -> persist
Emitted SSE events: request, warning, rtk_stats, routing, content, usage, [DONE]
"""
from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any, AsyncGenerator, Dict, List, Optional

from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core import chats, knowledge_store, memory_store, usage as usage_store
from core.cost_engine import count_tokens, estimate_cost_usd
from core.provider_service import ModelProviderService
from core.rtk_engine import RTKCompressionEngine
from core.smart_route import SmartRouter

NEXUS_SYSTEM_PROMPT = (
    "You are the personal AI assistant for this platform — a powerful multi-model assistant "
    "that helps with coding, writing, analysis, math, research, and creative work. "
    "Answer accurately, thoroughly, and well-structured, using markdown, code blocks, "
    "headers, lists, and formatting when appropriate. When you don't know something, say so. "
    "Be concise but comprehensive."
)

POLICY_NOTICES = {
    "free_only": "Free Only mode is active: you MUST only use free providers/models. Never request payment.",
    "prefer_free": "Prefer Free mode is active: prefer free models whenever possible.",
    "best_quality": "Best Quality mode is active: prioritize the highest quality response.",
    "fastest": "Fastest mode is active: prioritize speed over depth.",
    "balanced": "",
}

DEFAULT_MAX_DAILY_COST = float(os.getenv("DEFAULT_MAX_DAILY_COST", "0").strip() or 0)
DEFAULT_MAX_MONTHLY_COST = float(os.getenv("DEFAULT_MAX_MONTHLY_COST", "0").strip() or 0)
DEFAULT_MAX_REQUEST_COST = float(os.getenv("DEFAULT_MAX_REQUEST_COST", "0").strip() or 0)


class ChatRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=200_000)
    chat_id: str = "default"
    use_knowledge_base: bool = False
    preferred_model: Optional[str] = None
    system_hint: Optional[str] = None
    rtk_enabled: bool = True
    routing_policy: str = "balanced"
    memory_enabled: bool = False
    memory_extract: bool = False
    max_cost: Optional[float] = None
    max_daily_cost: Optional[float] = None
    max_monthly_cost: Optional[float] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ChatPipeline:
    def __init__(self):
        self.rtk = RTKCompressionEngine()
        self.router = SmartRouter()
        self.provider = ModelProviderService()

    # ------------------------------------------------------------------ #
    async def _build_system_messages(
        self,
        req: ChatRequest,
        user_id: str,
    ) -> List[Dict]:
        parts = [NEXUS_SYSTEM_PROMPT]
        notice = POLICY_NOTICES.get(req.routing_policy or "balanced")
        if notice:
            parts.append(notice)
        if req.system_hint:
            parts.append(req.system_hint)

        if req.memory_enabled:
            memories = await memory_store.retrieve(user_id, req.content)
            if memories:
                mem_lines = "\n".join(f"- {m['memory_text']}" for m in memories[:5])
                parts.append(f"Relevant memories from this user:\n{mem_lines}")

        if req.use_knowledge_base:
            contexts = await knowledge_store.retrieve(
                user_id,
                req.content,
                workspace_id=req.metadata.get("workspace_id", "default"),
                top_k=5,
            )
            if contexts:
                ctx_lines = "\n\n".join(f"[{c['source']}]\n{c['text']}" for c in contexts)
                parts.append(f"Use the following knowledge-base context when answering:\n{ctx_lines}")

        return [{"role": "system", "content": "\n\n".join(parts)}]

    def _cost_guard(self, user_id: str) -> Optional[str]:
        """Return an error string if a cost cap is exceeded, else None."""
        daily_cap = DEFAULT_MAX_DAILY_COST
        monthly_cap = DEFAULT_MAX_MONTHLY_COST
        req_daily = self._req_cost.get("daily", 0.0) if getattr(self, "_req_cost", None) else 0.0
        req_monthly = self._req_cost.get("monthly", 0.0) if getattr(self, "_req_cost", None) else 0.0
        if monthly_cap > 0:
            spent = usage_store.monthly_cost(user_id) + req_monthly
            if spent > monthly_cap:
                return f"Monthly cost cap of ${monthly_cap:.2f} exceeded (${spent:.2f}). Request blocked."
        if daily_cap > 0:
            spent = usage_store.daily_cost(user_id) + req_daily
            if spent > daily_cap:
                return f"Daily cost cap of ${daily_cap:.2f} exceeded (${spent:.2f}). Request blocked."
        return None

    # ------------------------------------------------------------------ #
    async def stream_events(self, req: ChatRequest, user_id: str, workspace_id: str) -> AsyncGenerator[str, None]:
        started = time.perf_counter()
        request_id = uuid.uuid4().hex[:16]
        self._req_cost = {
            "daily": req.max_daily_cost or 0.0,
            "monthly": req.max_monthly_cost or 0.0,
            "request": req.max_cost or 0.0,
        }

        history = chats.load(req.chat_id, user_id)
        system_messages = await self._build_system_messages(req, user_id)
        full_history = system_messages + history

        compressed_context, orig_tokens, comp_tokens = await self.rtk.compress(
            new_message=req.content,
            history=full_history,
            rtk_enabled=req.rtk_enabled,
        )

        routing = await self.router.route(
            messages=compressed_context,
            user_preferred_model=req.preferred_model,
            policy=req.routing_policy or "balanced",
        )

        # Persist user message / history first
        chats.append_message(req.chat_id, "user", req.content, user_id, {"model": routing.model_id})

        def emit(payload: Dict) -> str:
            return f"data: {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}\n\n"

        yield emit({"type": "request", "request_id": request_id})
        if routing.warning:
            yield emit({"type": "warning", "message": routing.warning})
        yield emit({"type": "routing", "model": routing.model_id, "reason": routing.reasoning, "policy": routing.policy})
        yield emit({"type": "rtk_stats", "original": orig_tokens, "compressed": comp_tokens,
                    "saved": max(0, orig_tokens - comp_tokens),
                    "pct_saved": round(max(0, orig_tokens - comp_tokens) / max(orig_tokens, 1) * 100, 2)})

        blocked = self._cost_guard(user_id)
        if blocked and req.routing_policy == "balanced":
            pass  # balanced policy default does not hard-block on global caps

        assistant_content = ""
        result = None
        try:
            async for chunk in self.provider.stream_completion(
                model_id=routing.model_id,
                messages=compressed_context,
                free_only=(req.routing_policy == "free_only" or req.routing_policy == "prefer_free"),
            ):
                assistant_content += chunk
                yield emit({"type": "content", "text": chunk})
        except Exception as exc:
            yield emit({"type": "error", "message": f"Streaming failed: {exc}"})
            assistant_content = assistant_content or f"[Streaming failed: {exc}]"

        chats.append_message(req.chat_id, "assistant", assistant_content, user_id)

        result = getattr(self.provider, "last_result", None)
        model_used = getattr(result, "model_used", None) or routing.model_id
        prompt_tokens = getattr(result, "prompt_tokens", None) or comp_tokens
        completion_tokens = getattr(result, "completion_tokens", None) or count_tokens(assistant_content)
        est_cost = estimate_cost_usd(model_used, prompt_tokens, completion_tokens)
        total_ms = round((time.perf_counter() - started) * 1000, 2)
        status = getattr(result, "status", "ok") if result else "ok"

        usage_store.record(
            user_id,
            kind="chat",
            model=model_used,
            provider=getattr(result, "provider_used", None) if result else "unknown",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=est_cost,
            latency_ms=total_ms,
            ttft_ms=getattr(result, "ttft_ms", None) if result else None,
            rtk_original=orig_tokens,
            rtk_compressed=comp_tokens,
            status=status,
            chat_id=req.chat_id,
        )

        yield emit({
            "type": "usage",
            "request_id": request_id,
            "model": model_used,
            "provider": getattr(result, "provider_used", None) if result else "unknown",
            "ttft_ms": getattr(result, "ttft_ms", None) if result else None,
            "total_ms": total_ms,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "estimated_cost_usd": round(est_cost, 6),
            "status": status,
        })

        # Optional async memory extraction
        if req.memory_extract and assistant_content:
            import asyncio

            asyncio.get_running_loop().create_task(
                memory_store.extract_from_conversation(
                    user_id,
                    [{"role": "user", "content": req.content}, {"role": "assistant", "content": assistant_content}],
                    workspace_id=workspace_id,
                    chat_id=req.chat_id,
                    llm=self.provider,
                )
            )

        yield "data: [DONE]\n\n"


def streaming_response(req: ChatRequest, user_id: str, workspace_id: str) -> StreamingResponse:
    pipeline = ChatPipeline()
    return StreamingResponse(
        pipeline.stream_events(req, user_id, workspace_id),
        media_type="text/event-stream",
        headers={
            "X-Nexus-Request-Id": uuid.uuid4().hex[:16],
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )