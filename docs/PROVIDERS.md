# Providers & Upstreams

NeXusOmni is provider-agnostic. The backend dispatches chat completions to
whichever upstream you configure — one or several, in a fallback chain.

## 1. Configuration priority

`core/provider_service.py` resolves the active upstream in this order:

1. **OmniRoute gateway** — `OMNIROUTE_URL` + `OMNIROUTE_API_KEY`
   (the full 300+ provider ecosystem with auto fallback).
2. **OpenRouter** — `OPENROUTER_API_KEY`.
3. **Any OpenAI-compatible endpoint** — `LLM_BASE_URL` + `LLM_API_KEY`
   (OpenAI, local Ollama/vLLM/LM Studio, etc.).
4. **Mock mode** — `LLM_MOCK=1` (canned, deterministic stream; zero cost,
   zero keys; used by tests and demos).

If a provider call fails mid-chat, the service walks the remaining chain
before surfacing the error to the frontend (`error` SSE event).

## 2. Setting up each upstream

### OmniRoute gateway (recommended for breadth)

```env
OMNIROUTE_URL=https://your-omniroute-host.example.com
OMNIROUTE_API_KEY=your-gateway-key
```

- Provides the 341-provider ecosystem, model catalogs via `/v1/models`,
  fallback, and circuit breaking on the gateway side.
- The backend merges the live gateway model list into the catalog
  (`core/model_api.py` + `core/catalog.py`) — new models appear dynamically,
  no code change.

### OpenRouter

```env
OPENROUTER_API_KEY=sk-or-v1-xxxxxxxx
```

- Single key, many providers, generous free-tier models (see
  [FREE_MODELS.md](FREE_MODELS.md)).

### OpenAI-compatible endpoint

```env
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=sk-xxxxxxxx
```

- Works with OpenAI, Anthropic-compatible bridges, Ollama (`http://host:11434/v1`),
  vLLM, LM Studio, Groq, Together, etc. Anything that speaks the
  `/chat/completions` shape.

### Mock mode

```env
LLM_MOCK=1
```

- Deterministic canned stream that exercises the entire SSE pipeline
  (request → routing → rtk_stats → content → usage → [DONE]) with no network
  and no keys. Never enabled in a real deployment you care about.

## 3. Keys management API (`/api/v1/keys`)

Provider-account keys can be managed at runtime (for gateway-style multi-account
setups, mimicking the OmniRoute connection model):

| Route | Purpose |
|---|---|
| `GET /keys` | List accounts (encrypted values never returned) |
| `POST /keys` | Create/upsert an account key |
| `PATCH /keys/{id}` | Update |
| `DELETE /keys/{id}` | Delete |
| `POST /keys/test` | Live-test a key against its provider |

- Stored Fernet-encrypted when `KEY_ENCRYPTION_SECRET` + `DATABASE_URL` are set
  (otherwise the JSON-file store is used).
- Test responses are sanitized — no raw upstream error dumps.

## 4. Provider/model catalogs

| Route | Returns |
|---|---|
| `GET /api/v1/models` | Merged registry + live gateway models (id, name, provider, tier, capabilities, context, prices, free status, auth type) |
| `GET /api/v1/providers` | Merged provider list with free-tier flags |
| `GET /api/v1/catalog/free` | Free-tier pool + stats |
| `GET /api/v1/catalog/stats` | Counts by availability/tier |

Model entries from OmniRoute upstream are matched against the local pricing
registry — free-tier models are detected from **actual price data**, not from
a hardcoded list (see [FREE_MODELS.md](FREE_MODELS.md) for the classification
algorithm).

## 5. Auth types & UI grouping

The frontend model selector groups the catalog by:

- **Free** (`free_status == "free"`) — guaranteed zero-token-cost.
- **Paid** — everything else, shown separately.
- Capability filters: Text / Code / Vision (from `capabilities`).

`auth_type` (`apikey`, `local`) drives the old OmniRoute connection center UI;
for NeXus routing it's informational.

## 6. Testing a provider endpoint

```bash
# 1. Health
curl http://localhost:8002/api/v1/health

# 2. Catalog with auth
curl -H "X-Nexus-Key: dev-token" http://localhost:8002/api/v1/models | head

# 3. Streaming chat (mock or real)
curl -N -X POST http://localhost:8002/api/v1/chat/stream \
  -H "Content-Type: application/json" \
  -H "X-Nexus-Key: dev-token" \
  -d '{"content":"Explain routing in one line"}'
```

You should see `routing` (model + reason), `content` deltas, `usage`, and `[DONE]`.

## 7. Troubleshooting provider issues

| Symptom | Likely cause → fix |
|---|---|
| `error` event immediately after `routing` | Key invalid/expired → check the provider env var; test with `/keys/test` |
| 401 on every call | `NEXUS_API_TOKEN` mismatch between BFF and backend |
| Empty catalog | Gateway unreachable (`OMNIROUTE_URL`) → confirm URL + key; registry models always exist |
| `Free Only` warning | No free model available for the request → check `/catalog/free` |
| Random timeouts | Serverless execution limits (see [DEPLOYMENT.md](DEPLOYMENT.md) §streaming note) |