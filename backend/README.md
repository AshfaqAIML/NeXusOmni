# NeXusOmni Backend

The FastAPI intelligence layer of NeXusOmni — one deployable service
(`uvicorn main:app`, default port **8002**) exposing `/api/v1/*`:

- Streaming SSE chat (`/chat/stream`) with typed events
  (`request / warning / routing / rtk_stats / content / usage / error / [DONE]`)
- Smart routing policies (`free_only` / `prefer_free` / `balanced` /
  `best_quality` / `fastest`) with a hard Free Only guarantee
- RTK prompt compression, cost guardrails, usage ledger
- Memory, knowledge base (RAG), agents, provider keys
- Dynamic model/providers catalog merged from OmniRoute/OpenRouter/custom
  upstreams
- JSON-file store by default (zero-config); optional Postgres + Qdrant
- Token auth (`X-Nexus-Key` / `Authorization: Bearer`) on every route except
  `/health`; CORS origins from `CORS_ORIGINS`
- Legacy NeXus endpoints preserved: `/health`, `/api/keys*`,
  `/api/models/local*`, `/messages/stream`

## Quickstart (zero-cost mock mode)

```bash
py -m venv .venv && .venv\Scripts\activate     # Windows
pip install -r requirements.txt
$env:LLM_MOCK="1"; $env:NEXUS_API_TOKEN="dev-token"
.\.venv\Scripts\python -m uvicorn main:app --port 8002
```

`GET http://localhost:8002/api/v1/health` → `{"status":"ok"}` · Swagger at `/docs`

## Tests

```bash
$env:LLM_MOCK="1"; $env:NEXUS_API_TOKEN="test-token"
$env:DATA_DIR="...\backend\tests\data"
.\.venv\Scripts\python -m pytest -q      # 21 passed
```

## Deploy

- Docker: `docker build -t nexus-backend .` (see `Dockerfile`)
- Render: `render.yaml` (rootDir `backend`, disk at `/data`)
- Env reference: `.env.example` · full product docs: [`../docs/`](../docs/)
  and [`../README.md`](../README.md)