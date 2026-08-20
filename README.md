<div align="center">

# NeXusOmni

### Every AI model. One intelligence layer.

**NeXusOmni** is a unified, cloud-hosted personal AI platform: a beautiful, rebranded
chat frontend (built on the MIT-licensed OmniRoute UI) paired with a FastAPI
intelligence backend — smart routing across 300+ LLM providers, a hard **Free Only**
guarantee, RTK prompt compression, memory, a personal knowledge base, and cost
guardrails — all behind one polished surface.

[Deploy](#quickstart) · [Architecture](docs/ARCHITECTURE.md) · [Docs](docs/) · [Security](docs/SECURITY.md)

</div>

---

## What it does

- **Unified chat** — one page that streams answers from the best model for the job,
  with markdown rendering, stop / retry / regenerate / copy, per-chat history, and a
  live model catalog fed from the backend (never hardcoded lists).
- **Smart routing** — five routing policies (`free_only`, `prefer_free`, `balanced`,
  `best_quality`, `fastest`) decide which provider handles each request, with a
  fallback chain and typed SSE trace events (`routing`, `rtk_stats`, `usage`, …).
- **Free Only guarantee** — when enabled, the backend *cannot* route to a paid model:
  the policy is enforced in the router itself, and a warning event is emitted if no
  free model is available. Zero-cost mock mode lets you try everything with no keys.
- **RTK prompt compression** — the RTK engine compresses prompts before they reach a
  paid provider, slashing token spend; stats surface in every conversation.
- **Memory & knowledge** — optional long-term memory (auto-extracted facts) and an
  uploadable knowledge base (RAG) that ground answers in your documents.
- **Cost protection** — per-request / daily / monthly caps, plus a running usage
  ledger.
- **Provider ecosystem** — OmniRoute gateway (300+ providers), OpenRouter, or any
  OpenAI-compatible endpoint; add your keys in one place, never in the browser.
- **One deployable backend** — a single FastAPI service (`uvicorn main:app`) with a
  JSON-file store by default (zero-config) and optional Postgres + Qdrant.

## Architecture in one picture

```
┌────────────────────────────┐         ┌─────────────────────────────────────┐
│  Frontend (Next.js)        │  HTTPS  │  Backend (FastAPI, /api/v1)         │
│  ┌──────────────────────┐  │  BFF    │  ┌───────────────────────────────┐  │
│  │ /chat ✓ /ai-preferences │ │ ──────▶ │  Chat pipeline (streaming SSE) │  │
│  │ Rebranded OmniRoute UI   │ │ X-Nexus-│  Smart router (policies)       │  │
│  └───────────┬──────────┘  │  Key    │  Provider service (fallbacks)   │  │
│              │             │  (env)   │  RTK engine · cost engine       │  │
│   /api/nexus/* BFF proxy   │         │  Memory · Knowledge (RAG)       │  │
│   (server-side only)       │         └──────────────┬──────────────────┘  │
└─────────────┬──────────────┘                        │                     │
              │                                       ├─▶ OmniRoute gateway   │
              │                                       ├─▶ OpenRouter          │
              │                                       ├─▶ OpenAI-compatible   │
              └───────────────────────────────────────┴─▶ Mock mode (zero $$) │
```

The frontend **never holds a backend secret**: the Next.js BFF injects
`X-Nexus-Key` server-side and strips cookies/authorization on ingress.

## Repository layout

```
NeXusOmni/
├── frontend/          # UI — OmniRoute foundation, rebranded + bridged
│   └── src/app/
│       ├── api/nexus/[...path]/route.ts   # BFF proxy (token injection)
│       └── (dashboard)/
│           ├── chat/page.tsx              # Unified chat
│           └── ai-preferences/page.tsx    # Routing/memory/knowledge defaults
├── backend/           # FastAPI intelligence service (single deployable)
│   ├── main.py        # app entry (uvicorn main:app, port 8002)
│   ├── core/          # pipeline, router, providers, RTK, stores, security
│   ├── routers/       # catalog, chat, keys, memory, knowledge, agents, usage
│   ├── tests/         # 21 passing tests (pytest)
│   ├── Dockerfile     # container image
│   └── render.yaml    # Render deploy blueprint
├── docker-compose.yml # local full-stack stack
├── vercel.json        # frontend security headers
├── .env.example       # unified environment template
└── docs/              # 7 reference documents (see below)
```

## Quickstart

### 1. Backend (zero-cost mock mode — no keys required)

```bash
cd backend
py -m venv .venv && .venv\Scripts\activate        # Windows
# python3 -m venv .venv && source .venv/bin/activate   # macOS/Linux
pip install -r requirements.txt

# Windows PowerShell
$env:LLM_MOCK="1"; $env:NEXUS_API_TOKEN="dev-token"; uvicorn main:app --port 8002
# macOS/Linux
LLM_MOCK=1 NEXUS_API_TOKEN=dev-token uvicorn main:app --port 8002
```

Verify: `curl http://localhost:8002/api/v1/health` → `{"status":"ok",…}`
(or fetch `http://localhost:8002/docs` for the interactive Swagger UI).

### 2. Frontend

```bash
cd frontend
npm install
npm run dev            # http://localhost:20128
```

The dev server mirrors `NEXUS_BACKEND_URL` (default `http://127.0.0.1:8002`) and
`NEXUS_API_TOKEN` into the BFF — the chat at `/chat` works immediately in mock mode.

### 3. Real providers (optional)

Pick one upstream in `backend/.env` (see [PROVIDERS.md](docs/PROVIDERS.md)):
`OMNIROUTE_URL`+`OMNIROUTE_API_KEY`, `OPENROUTER_API_KEY`, or
`LLM_BASE_URL`+`LLM_API_KEY`. Restart the backend — the catalog and routing pick it
up automatically.

## Tests

```bash
cd backend
$env:LLM_MOCK="1"; $env:NEXUS_API_TOKEN="test-token"
$env:DATA_DIR="...\backend\tests\data"
.\.venv\Scripts\python -m pytest -q     # 21 passed
```

## Deploying to the cloud

| Slice | Recommended | Config |
| --- | --- | --- |
| Backend API | Render (free tier) | `backend/render.yaml` — Ruby-free one-click |
| Backend API | Railway / Fly.io / Docker | `backend/Dockerfile` + `docker-compose.yml` |
| Frontend | Vercel / Cloudflare Pages | `vercel.json` + `NEXUS_BACKEND_URL`, `NEXUS_API_TOKEN` |
| Database | Neon / Supabase (optional) | `DATABASE_URL` + `KEY_ENCRYPTION_SECRET` |

Full walkthrough with checklists, disk persistence, and platform notes:
**[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)**

## Documentation

| Doc | Contents |
| --- | --- |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | End-to-end flow, modules, data model, SSE event schema |
| [DEPLOYMENT.md](docs/DEPLOYMENT.md) | Render / Vercel / Railway / Docker step-by-step |
| [SECURITY.md](docs/SECURITY.md) | Token model, CORS, key vault, SSRF, secrets hygiene |
| [PROVIDERS.md](docs/PROVIDERS.md) | Upstreams, key setup, testing provider endpoints |
| [FREE_MODELS.md](docs/FREE_MODELS.md) | Free-tier catalog, policies, cost math |
| [DEVELOPMENT.md](docs/DEVELOPMENT.md) | Repo walkthrough, adding features, test discipline |
| [TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Symptoms → fixes for common issues |

## License & attribution

The frontend foundation is the **OmniRoute** project (MIT licensed,
© its original authors), rebranded and extended for NeXusOmni. The backend
intelligence layer and all NeXus-specific code are original. See
`frontend/LICENSE` for the upstream MIT license text.