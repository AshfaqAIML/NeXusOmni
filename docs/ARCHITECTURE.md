# NeXusOmni Architecture

## 1. System overview

NeXusOmni is split into two cleanly separated slices that talk over plain HTTPS —
no monolith, no shared codebase:

```
Browser ──▶ Frontend (Next.js 16 / React 19, port 20128)
                │  /api/nexus/* (BFF, server-side route handler)
                ▼  X-Nexus-Key: <token>   X-User-Id / X-Workspace-Id
            Backend (FastAPI, port 8002, /api/v1)
                │
                ├─▶ OmniRoute gateway (OMNIROUTE_URL — 300+ providers)
                ├─▶ OpenRouter (OPENROUTER_API_KEY)
                ├─▶ OpenAI-compatible endpoint (LLM_BASE_URL + LLM_API_KEY)
                └─▶ Mock provider (LLM_MOCK=1 — zero-cost, canned stream)
```

### Why a BFF?

- The backend token (`NEXUS_API_TOKEN`) never reaches the browser. The
  `frontend/src/app/api/nexus/[...path]/route.ts` handler injects it into every
  upstream call and strips `cookie` / `authorization` / hop-by-hop headers on
  ingress, so a browser session can never leak into the backend.
- User/workspace isolation headers default server-side (`anonymous`/`default`),
  keeping chats, memory, and knowledge per-user even for anonymous guests.
- Streaming SSE responses (e.g. `chat/stream`) pass through as a passthrough
  body stream — no buffering of long answers.

## 2. Backend module map (`backend/`)

| Module | Responsibility |
| --- | --- |
| `main.py` | App assembly: CORS from env, routers, startup, legacy routes |
| `core/chat_pipeline.py` | **The chat brain.** System prompt build (policy notice, memory, RAG context), RTK compression, cost-cap guard, routing, streaming SSE events, usage telemetry, memory extraction |
| `core/smart_route.py` | Policy-based model selection (`free_only`, `prefer_free`, `balanced`, `best_quality`, `fastest`) with rationale string |
| `core/provider_service.py` | Upstream dispatch + **fallback chain** between providers; streaming completion |
| `core/rtk_engine.py` | RTK prompt compression + token accounting |
| `core/model_registry.py` | Static catalog of known models (tiers, capabilities, scores, pricing) |
| `core/model_api.py` | Dynamic upstream model listings (OmniRoute `/v1/models`, etc.) |
| `core/catalog.py` | Merged, dynamic model/provider catalog; free-pool classification from real pricing |
| `core/cost_engine.py` | USD cost estimation from prompt/completion tokens |
| `core/usage.py` | Usage ledger + summaries (per request: tokens, cost, latency) |
| `core/chats.py` | Conversation storage (JSON-file store, per-user) |
| `core/memory_store.py` | Long-term memory: extract, store, retrieve (keyword + local embeddings) |
| `core/knowledge_store.py` | RAG over uploaded documents: chunk, index, retrieve |
| `core/documents.py` | Document extraction (text/PDF/etc.) |
| `core/embeddings.py` | Embedding provider (optional API) with deterministic local fallback |
| `core/agents.py` | Agent runner (tools: `web_search`, `read_url`, `remember` — no code execution) |
| `core/security.py` | Token auth (`Authorization: Bearer` or `X-Nexus-Key`), Fernet key vault helpers |
| `core/store.py` | JSON-file storage primitives (per-user dirs under `DATA_DIR`) |
| `core/database.py` | Optional Postgres schema (key vault, usage, etc.) |
| `routers/*.py` | HTTP surface: `catalog`, `chat`, `keys`, `memory`, `knowledge`, `agents`, `usage` |

### HTTP surface (`/api/v1`)

| Route | Method | Purpose |
| --- | --- | --- |
| `/health` | GET | Liveness (no auth) |
| `/models` | GET | Merged dynamic model catalog |
| `/providers` | GET | Merged provider catalog |
| `/catalog/stats`, `/catalog/free` | GET | Stats + free-tier pool |
| `/chat/stream` | POST | **SSE streaming** chat |
| `/chat` | POST | Non-streaming chat (accumulated JSON) |
| `/chats`, `/chats/{id}` | GET/DELETE | History management |
| `/keys`, `/keys/{id}`, `/keys/test` | GET/POST/DELETE/PATCH | Provider-account keys (Fernet-encrypted at rest when vault configured) |
| `/memory`, `/memory/retrieve`, `/memory/extract`, `/memory/export`, `/memory/delete` | GET/POST | Memory CRUD |
| `/knowledge`, `/knowledge/upload`, `/knowledge/retrieve/{id}`, `/knowledge/rebuild` | GET/POST | Knowledge base |
| `/agents`, `/agents/run` | GET/POST | Agent execution |
| `/usage`, `/usage/records` | GET | Cost/token telemetry |

Legacy NeXus endpoints are preserved for backward compatibility:
`/health`, `/api/keys*`, `/api/models/local*`, `/messages/stream`.

## 3. Chat request pipeline

```
POST /api/v1/chat/stream  (ChatRequest JSON)
  │  content · chat_id · preferred_model · routing_policy
  │  rtk_enabled · memory_enabled · memory_extract · use_knowledge_base
  ▼
1. Cost-cap guard          (daily/monthly/request caps — reject early)
2. System prompt build     (base assistant prompt + policy notice
                            + memory retrieval (if enabled)
                            + RAG context (if enabled))
3. RTK compression         (prompt → compressed tokens; emits rtk_stats)
4. Smart routing           (policy + preferred model + availability; emits routing)
5. Append user message     (chats store, per chat_id/user)
6. Provider dispatch       (stream_completion with provider fallback chain)
7. Emit content events     (SSE: {"type":"content","text":…})
8. Usage event             (model, tokens, cost, latency; persisted to ledger)
9. Memory extraction       (optional, async after completion)
10. [DONE]
```

### SSE event schema

Every frame is `data: {json}` on its own line, terminated by `data: [DONE]`.
The frontend parses per **frame** (`\n\n`-separated), never per network packet.

| Event (`type`) | Payload highlights | Meaning |
| --- | --- | --- |
| `request` | `request_id` | Stream accepted |
| `warning` | `message` | Policy/availability notice (e.g. Free Only with no free model left) |
| `routing` | `model`, `reason`, `policy` | Which model was chosen and why |
| `rtk_stats` | `original`, `compressed`, `saved` | RTK compression accounting |
| `content` | `text` | One delta chunk of the answer |
| `usage` | `model`, `prompt_tokens`, `completion_tokens`, `estimated_cost_usd`, `total_ms` | Final accounting |
| `error` | `message` | Terminal routing/provider error (HTTP 502 wrapper) |
| `[DONE]` | — | Stream finished |

## 4. Smart routing

`core/smart_route.py` chooses the target model using, in priority order:

1. **Preferred model** (explicit `preferred_model`) if available and policy-compliant.
2. **Policy scoring** over the merged catalog:
   - `free_only` — hard filter: only `free_status == "free"` candidates.
   - `prefer_free` — free candidates first; paid only as fallback.
   - `best_quality` — highest `reasoning_score`/quality signals.
   - `fastest` — lowest `latency_ms`.
   - `balanced` — weighted blend of quality, speed, and price.
3. Fallback chain across configured providers if the primary call fails
   (`provider_service` retries on the next upstream; mock never falls back).

The router returns a **reasoning string** that is streamed to the client in the
`routing` event, so every answer is explainable.

## 5. Storage & data model

- **Default (zero-config):** JSON-file store under `DATA_DIR` (default `./data`).
  Per-user directories: `{DATA_DIR}/{user_id}/chats|memory|knowledge|usage`.
- **Optional Postgres** (`DATABASE_URL` + `KEY_ENCRYPTION_SECRET`): key vault and
  durable records. API keys are Fernet-encrypted at rest with the
  encryption secret (`core/database.py`, `core/security.py`).
- **Vector search (optional):** Qdrant (`QDRANT_URL`) when configured; otherwise
  deterministic local hashed embeddings + keyword scoring with stemming.

## 6. Frontend (`frontend/`)

- **Foundation:** OmniRoute (MIT) Next.js 16 app — Tailwind v4 design tokens,
  Zustand stores, 300+ provider catalog UI.
- **Rebrand:** `src/shared/constants/branding.ts` holds the NeXusOmni identity
  (name, tagline, colors); `globals.css` tokens, `manifest.ts`, `layout.tsx`,
  favicons, and sidebar branding were swapped; MIT attribution preserved.
- **New surface:**
  - `/chat` — unified chat (this document's pipeline consumer).
  - `/ai-preferences` — defaults for the chat (routing policy, Free Only, RTK,
    memory, knowledge, preferred model) persisted to `nexus-ai-prefs` and
    hydrated into every new conversation via `src/shared/utils/nexusPrefs.ts`.
  - `src/app/api/nexus/[...path]/route.ts` — the BFF proxy (§1).
- The OmniRoute dashboard (providers, endpoint config, analytics, playgrip) keeps
  working side by side with the new product surface.

## 7. Security posture (summary)

See [SECURITY.md](SECURITY.md) for the full model. In short: token auth on every
`/api/v1` route except `/health`; CORS origins from `CORS_ORIGINS` (never
`*` in production); no API keys in the browser; Fernet key vault for
provider credentials; STRIPS hop-by-hop/cookie headers in the BFF; SSRF-aware
upstream targets (base URLs are operator-supplied); no code-execution tools in
agents.