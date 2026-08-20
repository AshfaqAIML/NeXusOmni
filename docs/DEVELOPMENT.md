# Development Guide

Everything you need to develop NeXusOmni locally, add features, and keep the
21-backend / lint / typecheck gates green.

## 1. Toolchain

| Tool | Version (tested) |
|---|---|
| Python | 3.13.2 (`py -3` on Windows) |
| Node.js | ≥ 22.22 < 23 or ≥ 24 < 27 (v24.18.0 tested) |
| npm | 11.x |
| Docker | optional (compose) |

## 2. Repo walkthrough

```
NeXusOmni/
├── backend/
│   ├── main.py            # FastAPI entry (port 8002 default)
│   ├── core/              # domain logic (no HTTP)
│   ├── routers/           # HTTP surface (/api/v1/*)
│   ├── tests/             # pytest suite (21 tests)
│   ├── requirements.txt   # pip deps
│   ├── pytest.ini
│   ├── Dockerfile         # container image
│   └── render.yaml        # Render blueprint
├── frontend/
│   ├── src/app/
│   │   ├── api/nexus/[...path]/route.ts   # BFF proxy
│   │   └── (dashboard)/
│   │       ├── chat/page.tsx              # unified chat
│   │       └── ai-preferences/page.tsx
│   └── src/shared/
│       ├── constants/branding.ts          # product identity
│       └── utils/nexusPrefs.ts            # chat defaults store
├── docs/                  # this documentation set
├── docker-compose.yml     # local full stack
├── vercel.json            # frontend headers
└── .env.example           # unified env template
```

### Backend conventions

- **Loosely coupled `core/` modules** — pure logic, no FastAPI imports.
- **`routers/` are thin** — parse/validate (Pydantic models), auth dependency,
  delegate to `core/`, serialize.
- **Async-first** — streaming is an `AsyncGenerator` of SSE frames
  (`core/chat_pipeline.py::stream_events`), consumed by both
  `StreamingResponse` and the non-streaming `/chat` wrapper.
- **Stores are swappable** — `core/store.py` (JSON files) can be exchanged for
  Postgres without touching routers.

### Frontend conventions

- 2 spaces, double quotes, semicolons (Prettier enforces).
- UI tokens: `bg-surface`, `text-text-main`, `border-border`, `bg-primary`,
  `text-text-muted` — never hardcode hex colors; the palette lives in
  `src/app/globals.css` and `src/shared/constants/branding.ts`.
- Material Symbols icon font (self-hosted) — icon names like `forum`, `tune`.
- New backend calls MUST go through `/api/nexus/*` (the BFF); never call the
  backend directly from the browser.

## 3. Local development loop

```bash
# Terminal 1 — backend (mock mode)
cd backend
$env:LLM_MOCK="1"; $env:NEXUS_API_TOKEN="dev-token"
.\.venv\Scripts\python -m uvicorn main:app --host 127.0.0.1 --port 8002

# Terminal 2 — frontend
cd frontend
npm run dev          # http://localhost:20128
```

- Hot reload both sides.
- Swagger UI at `http://localhost:8002/docs` for manual endpoint poking.
- Chat at `/chat`; preferences at `/ai-preferences`.
- The OmniRoute dashboard pages (providers, endpoints, analytics) remain
  available for testing the upstream ecosystem UI.

## 4. Running the tests

```bash
cd backend
$env:LLM_MOCK="1"; $env:NEXUS_API_TOKEN="test-token"
$env:DATA_DIR="C:\...\NeXusOmni\backend\tests\data"
.\.venv\Scripts\python -m pytest -q        # 21 passed, 0 failed
```

Tests (`tests/`) cover: API surface + auth, streaming SSE event order, RTK
compression, Free Only enforcement, memory, knowledge, usage telemetry, agents.

### Frontend validation

```bash
cd frontend
npm run typecheck:core    # TypeScript — must be clean
npx eslint <changed files> # lint new files; repo-wide lint uses suppressions
npm run build             # production build (slow — ~10-25 min)
```

The repo ships an AGENTS.md with extensive gates (coverage 60%+, doc
validation, etc.) — when contributing to the OmniRoute-derived UI, follow its
rules for the touched area (worktree isolation, tests with PRs). NeXus-specific
new code (chat, prefs, BFF) keeps its own lightweight bar: typecheck + lint
clean.

## 5. Adding a feature (example: a new SSE event)

1. Backend: emit the event in `chat_pipeline.py::stream_events`
   (`yield emit({"type": "my_event", ...})`).
2. Backend: add a test asserting the frame arrives in order
   (see `tests/test_api.py` streaming test).
3. Frontend: handle the event in the `handleEvent` switch in `chat/page.tsx`.
4. Docs: update the SSE schema table in `docs/ARCHITECTURE.md`.

Adding a new API route: create `routers/x.py`, register in `main.py`,
depend on `require_token`, delegate to a `core/` module, test it.

## 6. Adding a provider/model

1. `core/model_registry.py` — register the model (tier, capabilities, pricing,
   scores). Free/paid flows from pricing automatically.
2. `core/provider_service.py` — plug in dispatch for a new transport if it
   isn't OpenAI-compatible.
3. No frontend change needed — the catalog is dynamic.

## 7. Rebranding or theming

All identity tokens live in:

- `frontend/src/shared/constants/branding.ts` (name, tagline, colors)
- `frontend/src/app/globals.css` (`:root` + `.dark` blocks)
- `frontend/public/*.svg|png|ico` (favicon/app icons — regenerate SVGs in the
  hub style, then rasterize PNGs at 180/192/512 + ico)

The instance name shown in the sidebar/header can also be customized at
runtime via the dashboard settings (`instanceName`, persisted in the app DB).

## 8. Known local pitfalls

- `npm run build` is memory-hungry (webpack workers ~2GB). Close heavy apps.
- `.venv` and `node_modules` are gitignored — never commit them.
- Always `X-Nexus-Key` on curl calls to non-`/health` routes (401 otherwise).
- If `uvicorn` won't bind the port, another process holds it; change `--port`.