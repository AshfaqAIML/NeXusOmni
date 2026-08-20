"""Usage telemetry and cost guards.

Records every request into a per-user ledger and provides aggregates for the
Usage dashboard plus daily/monthly cost enforcement for cost protection.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from core import store

USAGE_KIND = "usage"


def _ledger(user_id: str) -> list:
    return store.ensure_blob(USAGE_KIND, "ledger", [], user_id=user_id)


def _save(user_id: str, ledger: list) -> None:
    store.save_json(f"{USAGE_KIND}/ledger.json", ledger, user_id=user_id)


def record(
    user_id: str,
    *,
    kind: str,
    model: str,
    provider: str,
    prompt_tokens: int,
    completion_tokens: int,
    cost_usd: float,
    latency_ms: float,
    ttft_ms: Optional[float] = None,
    rtk_original: int = 0,
    rtk_compressed: int = 0,
    status: str = "ok",
    chat_id: str = "",
) -> Dict[str, Any]:
    entry = {
        "ts": time.time(),
        "kind": kind,
        "model": model,
        "provider": provider,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
        "cost_usd": round(cost_usd, 8),
        "latency_ms": round(latency_ms, 2),
        "ttft_ms": round(ttft_ms, 2) if ttft_ms is not None else None,
        "rtk_original": rtk_original,
        "rtk_compressed": rtk_compressed,
        "rtk_saved": max(0, rtk_original - rtk_compressed),
        "status": status,
        "chat_id": chat_id,
    }
    ledger = _ledger(user_id)
    ledger.append(entry)
    # Keep the last 5000 records per user.
    if len(ledger) > 5000:
        ledger = ledger[-5000:]
    _save(user_id, ledger)
    return entry


def cost_since(user_id: str, since_ts: float) -> float:
    ledger = _ledger(user_id)
    return round(sum(e.get("cost_usd", 0.0) for e in ledger if e.get("ts", 0) >= since_ts), 8)


def daily_cost(user_id: str) -> float:
    import datetime

    now = datetime.datetime.now(datetime.timezone.utc)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    return cost_since(user_id, start)


def monthly_cost(user_id: str) -> float:
    import datetime

    now = datetime.datetime.now(datetime.timezone.utc)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
    return cost_since(user_id, start)


def summary(user_id: str, days: int = 30) -> Dict[str, Any]:
    ledger = _ledger(user_id)
    cutoff = time.time() - days * 86400
    window = [e for e in ledger if e.get("ts", 0) >= cutoff]

    total_cost = sum(e.get("cost_usd", 0.0) for e in window)
    total_requests = len(window)
    total_prompt = sum(e.get("prompt_tokens", 0) for e in window)
    total_completion = sum(e.get("completion_tokens", 0) for e in window)
    total_saved = sum(e.get("rtk_saved", 0) for e in window)

    by_model: Dict[str, Dict[str, Any]] = {}
    by_provider: Dict[str, Dict[str, Any]] = {}
    by_kind: Dict[str, int] = {}
    for e in window:
        bucket = by_model.setdefault(
            e.get("model", "unknown"), {"requests": 0, "tokens": 0, "cost": 0.0}
        )
        bucket["requests"] += 1
        bucket["tokens"] += e.get("total_tokens", 0)
        bucket["cost"] += e.get("cost_usd", 0.0)

        bucket = by_provider.setdefault(
            e.get("provider", "unknown"), {"requests": 0, "tokens": 0, "cost": 0.0}
        )
        bucket["requests"] += 1
        bucket["tokens"] += e.get("total_tokens", 0)
        bucket["cost"] += e.get("cost_usd", 0.0)

        by_kind[e.get("kind", "chat")] = by_kind.get(e.get("kind", "chat"), 0) + 1

    return {
        "window_days": days,
        "total_requests": total_requests,
        "total_cost_usd": round(total_cost, 8),
        "total_prompt_tokens": total_prompt,
        "total_completion_tokens": total_completion,
        "total_tokens": total_prompt + total_completion,
        "rtk_tokens_saved": total_saved,
        "total_tokens_saved": total_saved,
        "total_tokens": total_prompt + total_completion,
        "rtk_tokens_saved": total_saved,
        "lti30": round(total_saved / max(total_prompt + total_completion, 1) * 100, 2),
        "by_model": sorted(by_model.items(), key=lambda kv: kv[1]["tokens"], reverse=True)[:20],
        "by_provider": sorted(by_provider.items(), key=lambda kv: kv[1]["tokens"], reverse=True)[:20],
        "by_kind": by_kind,
        "daily_cost_usd": daily_cost(user_id),
        "monthly_cost_usd": monthly_cost(user_id),
    }