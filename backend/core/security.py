"""Security helpers: optional bearer-token auth and CORS policy.

The backend is primarily reached through the Next.js BFF, which injects the
`NEXUS_API_TOKEN`. In direct deployments the token gates every /api/v1 call
unless NEXUS_API_TOKEN is left empty (personal LAN only).
"""
from __future__ import annotations

import hmac
import os
from typing import List

from fastapi import Header, HTTPException, Request


def api_token() -> str:
    return os.getenv("NEXUS_API_TOKEN", "").strip()


def cors_origins() -> List[str]:
    raw = os.getenv("CORS_ORIGINS", "").strip()
    if not raw:
        return ["http://localhost:20128", "http://localhost:3000"]
    return [o.strip() for o in raw.split(",") if o.strip()]


def cors_allow_credentials() -> bool:
    return os.getenv("CORS_ALLOW_CREDENTIALS", "true").lower() in ("1", "true", "yes")


def check_api_token(token: str) -> None:
    expected = api_token()
    if not expected:
        return
    if not token:
        raise HTTPException(status_code=401, detail="Missing X-Nexus-Key header")
    if not hmac.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid API token")


def require_token(x_nexus_key: str = Header(default="")) -> None:
    """FastAPI dependency used on protected routes."""
    check_api_token(x_nexus_key)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"