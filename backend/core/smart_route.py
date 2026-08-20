"""Smart routing with cost-policy enforcement.

Policies:
- free_only  : never route to a paid model; block paid user selections.
- prefer_free: prefer free models, allow paid only if explicitly requested.
- balanced   : intent-based routing across free and premium.
- best_quality: prefer the highest-scoring capable model.
- fastest    : prefer the fastest available model.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

import tiktoken
from pydantic import BaseModel

from core.cost_engine import get_pricing
from core.model_registry import ModelTier, get_all_models

ROUTING_POLICIES = ("free_only", "prefer_free", "balanced", "best_quality", "fastest")


class RoutingDecision(BaseModel):
    model_id: str
    reasoning: str
    estimated_context_length: int
    policy: str = "balanced"
    warning: Optional[str] = None


class SmartRouter:
    def __init__(self):
        self.model_map = {
            "coding": "openai/gpt-oss-120b:free",
            "math": "nvidia/nemotron-3-super-120b-a12b:free",
            "creative": "google/gemma-4-31b-it:free",
            "long_context": "nvidia/nemotron-3-super-120b-a12b:free",
            "default": "google/gemma-4-31b-it:free",
        }
        self.encoder = tiktoken.get_encoding("cl100k_base")

    def _estimate_tokens(self, messages: List[Dict]) -> int:
        return sum(len(self.encoder.encode(str(m.get("content", "")))) for m in messages)

    def _classify_intent(self, prompt: str) -> str:
        p = prompt.lower()
        if re.search(r"\b(def |class |import |public |void |func |function |const |let |var |#include)\b", p) or "```" in p:
            return "coding"
        if re.search(r"\b(integral|derivative|solve|equation|theorem|prove|calculate)\b", p):
            return "math"
        if re.search(r"\b(write a story|poem|creative|screenplay|novel|fiction)\b", p):
            return "creative"
        return "default"

    def is_free_model(self, model_id: str) -> bool:
        return get_pricing(model_id) == (0.0, 0.0) or ":free" in model_id

    def _quality_rank(self, model_id: str) -> float:
        """Rank a model by registry score; unknown/upstream ids get 0."""
        for m in get_all_models():
            if m.id == model_id or f"{m.provider}/{m.id}" == model_id or f"{m.provider}/{m.id}:free" == model_id:
                return m.reasoning_score + m.coding_score + m.math_score or 0.0
        return 0.0

    def _speed_rank(self, model_id: str) -> float:
        for m in get_all_models():
            if m.id == model_id or f"{m.provider}/{m.id}" == model_id or f"{m.provider}/{m.id}:free" == model_id:
                return float(m.speed_tokens_per_sec or 0) or 0.0
        return 0.0

    def _candidates(self) -> List[str]:
        """All known model IDs that map to an upstream-usable identifier."""
        ids = set()
        for m in get_all_models():
            if m.tier in (ModelTier.FREE, ModelTier.LOCAL):
                ids.add(f"{m.provider}/{m.id}")
                ids.add(f"{m.provider}/{m.id}:free" if not m.id.endswith(":free") else m.id)
            else:
                ids.add(f"{m.provider}/{m.id}")
        ids.update(f for f in self.model_map.values())
        return list(ids)

    async def route(
        self,
        messages: List[Dict],
        user_preferred_model: Optional[str] = None,
        policy: str = "balanced",
    ) -> RoutingDecision:
        policy = policy if policy in ROUTING_POLICIES else "balanced"
        token_count = self._estimate_tokens(messages)
        prompt = messages[-1].get("content", "") if messages else ""
        intent = self._classify_intent(prompt)

        if policy == "free_only":
            if user_preferred_model and user_preferred_model != "auto":
                if self.is_free_model(user_preferred_model):
                    return RoutingDecision(
                        model_id=user_preferred_model,
                        reasoning=f"User-selected free model kept under free-only policy.",
                        estimated_context_length=token_count,
                        policy=policy,
                    )
                fallback = self._best_free_for(intent)
                return RoutingDecision(
                    model_id=fallback,
                    reasoning=(
                        f"Model '{user_preferred_model}' is not free. Free-only policy blocked it; "
                        f"routed to free model '{fallback}'."
                    ),
                    estimated_context_length=token_count,
                    policy=policy,
                    warning=(
                        f"'{user_preferred_model}' requires payment. Free Only mode selected '{fallback}' instead."
                    ),
                )
            best = self._best_free_for(intent)
            return RoutingDecision(
                model_id=best,
                reasoning=f"Free-only policy. Intent '{intent}' routed to free model '{best}'.",
                estimated_context_length=token_count,
                policy=policy,
            )

        if user_preferred_model and user_preferred_model != "auto":
            if policy == "prefer_free" and not self.is_free_model(user_preferred_model):
                fallback = self._best_free_for(intent)
                return RoutingDecision(
                    model_id=fallback,
                    reasoning=(
                        f"Prefer-free policy rerouted paid selection '{user_preferred_model}' to free '{fallback}'."
                    ),
                    estimated_context_length=token_count,
                    policy=policy,
                    warning=(
                        f"Prefer Free replaced '{user_preferred_model}' with '{fallback}' to avoid cost."
                    ),
                )
            return RoutingDecision(
                model_id=user_preferred_model,
                reasoning="User explicitly selected model.",
                estimated_context_length=token_count,
                policy=policy,
            )

        if policy == "best_quality":
            candidates = self._candidates()
            chosen = max(candidates, key=self._quality_rank)
            return RoutingDecision(
                model_id=chosen,
                reasoning=f"Best-quality policy. Selected highest-scoring model '{chosen}'.",
                estimated_context_length=token_count,
                policy=policy,
            )

        if policy == "fastest":
            candidates = self._candidates()
            chosen = max(candidates, key=self._speed_rank)
            return RoutingDecision(
                model_id=chosen,
                reasoning=f"Fastest policy. Selected fastest model '{chosen}'.",
                estimated_context_length=token_count,
                policy=policy,
            )

        # balanced
        selected = self.model_map.get(intent, self.model_map["default"])
        return RoutingDecision(
            model_id=selected,
            reasoning=f"Intent: '{intent}'. Routed to {selected}.",
            estimated_context_length=token_count,
            policy=policy,
        )

    def _best_free_for(self, intent: str) -> str:
        candidates = [self.model_map.get(intent), self.model_map["default"]]
        candidates += [m for m in self._candidates() if self.is_free_model(m)]
        seen = set()
        result = None
        for c in candidates:
            if not c or c in seen or not self.is_free_model(c):
                continue
            seen.add(c)
            result = c
            break
        return result or self.model_map["default"]