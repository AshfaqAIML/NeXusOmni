"""Unified model/provider catalog.

Merges:
1. The NeXus static registry (core.model_registry) with rich metadata.
2. The live OmniRoute gateway catalog (fetched from OMNIROUTE_URL /v1/models
   when a gateway is configured) so the product reflects the real provider
   ecosystem instead of a hardcoded list.

Every entry is classified with authentication type, free-tier status,
capabilities, and availability.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

import httpx

from core.cost_engine import get_pricing
from core.model_registry import (
    ModelCapability,
    ModelTier,
    ProviderType,
    get_all_models,
    get_all_providers,
)

AUTH_TYPES = ("none", "oauth", "apikey", "webcookie", "local")
FREE_STATUS = ("free", "free_trial", "paid", "unknown")

CAPABILITY_MAP = {
    "coding": "coding",
    "reasoning": "reasoning",
    "math": "math",
    "creative": "creative",
    "vision": "vision",
    "long_context": "long_context",
    "fast": "fast_inference",
    "image_generation": "image_generation",
    "speech": "speech",
}


def _auth_type_for_model(m: Any) -> str:
    if m.tier == ModelTier.LOCAL:
        return "local"
    if m.provider == "openrouter":
        return "apikey"
    if m.provider == "ollama":
        return "local"
    return "apikey"


def classify_model(model_id: str, registry_model: Optional[Any] = None) -> Dict[str, Any]:
    """Free/paid classification from actual pricing data."""
    in_p, out_p = get_pricing(model_id)
    is_free = in_p == 0.0 and out_p == 0.0
    tier = "free" if is_free else "paid"
    if registry_model and registry_model.tier in (ModelTier.FREE, ModelTier.LOCAL):
        tier = "free"
    elif registry_model and registry_model.tier == ModelTier.PREMIUM:
        tier = "paid"
    return {
        "free_status": tier,
        "input_price_per_1m": in_p,
        "output_price_per_1m": out_p,
        "auth_type": _auth_type_for_model(registry_model) if registry_model else "apikey",
    }


def registry_models() -> List[Dict[str, Any]]:
    out = []
    for m in get_all_models():
        classification = classify_model(f"{m.provider}/{m.id}", m)
        caps = [c.value for c in m.capabilities]
        if m.vision:
            caps.append("vision")
        out.append(
            {
                "id": f"{m.provider}/{m.id}",
                "model": m.id,
                "name": m.name,
                "provider": m.provider,
                "provider_name": next(
                    (p.name for p in get_all_providers() if p.id == m.provider), m.provider
                ),
                "tier": m.tier.value,
                "context_window": m.context_window,
                "capabilities": sorted(set(caps)),
                "reasoning_score": m.reasoning_score,
                "coding_score": m.coding_score,
                "math_score": m.math_score,
                "latency_ms": m.latency_ms,
                "speed_tokens_per_sec": m.speed_tokens_per_sec,
                "description": m.description,
                "tags": m.tags,
                "available": m.available,
                "free_status": classification["free_status"],
                "auth_type": classification["auth_type"],
                "input_price_per_1m": classification["input_price_per_1m"],
                "output_price_per_1m": classification["output_price_per_1m"],
                "source": "registry",
            }
        )
    return out


def _provider_type_str(p: Any) -> str:
    return p.type.value if isinstance(p.type, ProviderType) else str(p.type)


def registry_providers() -> List[Dict[str, Any]]:
    out = []
    for p in get_all_providers():
        has_free = any(
            classify_model(f"{p.id}/{m.id}", m)["free_status"] == "free"
            for m in get_all_models()
            if m.provider == p.id
        )
        out.append(
            {
                "id": p.id,
                "name": p.name,
                "type": _provider_type_str(p),
                "requires_api_key": p.requires_api_key,
                "has_free_tier": has_free or p.has_free_tier,
                "description": p.description,
                "website": p.website,
                "source": "registry",
            }
        )
    return out


async def gateway_models() -> List[Dict[str, Any]]:
    """Fetch the live OmniRoute model catalog (OpenAI-compatible /v1/models)."""
    base = os.getenv("OMNIROUTE_URL", "").strip().rstrip("/")
    if not base:
        return []
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=True) as client:
            resp = await client.get(
                f"{base}/v1/models",
                headers={"Authorization": "Bearer " + (os.getenv("OMNIROUTE_API_KEY", "") or "")},
            )
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        return []

    rows = data.get("data", data if isinstance(data, list) else [])
    out = []
    for row in rows:
        if isinstance(row, str):
            mid = row
            model_name, provider_name, provider_id = mid, mid.split("/")[0], mid.split("/")[0]
            ext = {}
        else:
            mid = row.get("id", "")
            ext = row if isinstance(row, dict) else {}
            model_name = ext.get("name") or mid
            provider_id = ext.get("provider", mid.split("/")[0] if "/" in mid else "gateway")
            provider_name = ext.get("provider_name") or provider_id
        if not mid:
            continue
        classification = classify_model(mid, None)
        out.append(
            {
                "id": mid,
                "model": mid,
                "name": model_name,
                "provider": provider_id,
                "provider_name": provider_name,
                "context_window": ext.get("context_length") or ext.get("context_window") or 128000,
                "capabilities": ext.get("capabilities") or _infer_capabilities(mid),
                "description": ext.get("description") or "",
                "available": ext.get("available", True),
                "free_status": classification["free_status"],
                "auth_type": _gateway_auth(provider_id),
                "input_price_per_1m": 0.0,
                "output_price_per_1m": 0.0,
                "source": "gateway",
            }
        )
    return out


def _gateway_auth(provider_id: str) -> str:
    noauth = {"felo-web", "duckduckgo-web", "veoaifree-web", "theoldllm", "opencode", "auggie"}
    if provider_id in noauth:
        return "none"
    return "apikey"


def _infer_capabilities(model_id: str) -> List[str]:
    caps = []
    mid = model_id.lower()
    if "code" in mid or "coder" in mid:
        caps.append("coding")
    if "reason" in mid or "think" in mid:
        caps.append("reasoning")
    if "vision" in mid or "vl" in mid:
        caps.append("vision")
    if "flash" in mid or "mini" in mid or "nano" in mid or "8b" in mid or "3b" in mid:
        caps.append("fast")
    return list(set(caps))


async def get_free_pool() -> List[Dict[str, Any]]:
    """Free models across every source, deduplicated by id."""
    pool: Dict[str, Dict[str, Any]] = {}
    for m in registry_models():
        if m["free_status"] == "free":
            pool[m["id"]] = m
    for m in await gateway_models():
        if m["free_status"] == "free":
            pool.setdefault(m["id"], m)
    return sorted(pool.values(), key=lambda m: m.get("free_status") == "free", reverse=True)


async def merged_models() -> List[Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = {}
    for m in registry_models():
        merged[m["id"]] = m
    for m in await gateway_models():
        existing = merged.get(m["id"])
        if existing:
            merged[m["id"]] = {**existing, **m, "source": "both"}
        else:
            merged[m["id"]] = m
    return sorted(merged.values(), key=lambda m: (m.get("provider") or "", m.get("model") or ""))


async def merged_providers() -> List[Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = {}
    for p in registry_providers():
        merged[p["id"]] = p
    for m in await gateway_models():
        pid = m.get("provider", "gateway")
        if pid not in merged:
            merged[pid] = {
                "id": pid,
                "name": m.get("provider_name", pid),
                "type": "cloud_api",
                "requires_api_key": _gateway_auth(pid) == "apikey",
                "has_free_tier": m.get("free_status") == "free",
                "description": "Live from OmniRoute gateway",
                "website": "",
                "source": "gateway",
            }
        else:
            if m.get("free_status") == "free":
                merged[pid]["has_free_tier"] = True
    return sorted(merged.values(), key=lambda p: p["id"])


async def stats() -> Dict[str, Any]:
    models = await merged_models()
    providers = await merged_providers()
    free = [m for m in models if m.get("free_status") == "free"]
    noauth = [m for m in models if m.get("auth_type") == "none"]
    oauth = [m for m in models if m.get("auth_type") == "oauth"]
    apikey = [m for m in models if m.get("auth_type") == "apikey"]
    local = [m for m in models if m.get("auth_type") == "local"]
    return {
        "providers": len(providers),
        "models": len(models),
        "free_models": len(free),
        "no_auth_models": len(noauth),
        "oauth_models": len(oauth),
        "apikey_models": len(apikey),
        "local_models": len(local),
        "updated_at": None,
        "note": (
            "Catalog is dynamically merged from the NeXus registry and the live "
            "OmniRoute gateway when OMNIROUTE_URL is configured. Free-tier numbers "
            "reflect current provider terms, not permanent guarantees."
        ),
    }