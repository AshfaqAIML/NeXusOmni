# Free Models & the "Free Only" Guarantee

NeXusOmni is designed around a simple promise: **when Free Only is on, you will
never be charged.** The router enforces it, not the chat UI.

## 1. How free status is computed

Free/paid is a **data-driven classification**, not a hardcoded list.

`core/catalog.py::classify_model()`:

```
input_price_per_1m == 0.0 AND output_price_per_1m == 0.0  → free_status = "free"
```

Registry models with `tier` `free` or `local` are also free; `premium` is paid.
Pricing lives in `core/cost_engine.py` / `core/model_registry.py` and is
merged with the live upstream catalog (OmniRoute `/v1/models`).

> Free-tier numbers reflect current provider terms — they are not permanent
> guarantees. Re-check `/api/v1/catalog/free` before relying on a specific
> model for production workloads.

## 2. Routing policies

| Policy | Behavior |
|---|---|
| `free_only` | **Hard filter** — only `free_status == "free"` candidates. If none are available, the router emits a `warning` event and fails the request rather than silently upgrading to a paid model. |
| `prefer_free` | Free models first; paid only when no free model can serve the request. |
| `balanced` | Quality/speed/price blend — may select paid. (Default.) |
| `best_quality` | Highest quality signal regardless of price. |
| `fastest` | Lowest latency regardless of price. |

The chat UI maps the **Free Only** toggle to `routing_policy: "free_only"`, and
the AI Preferences page can set it as a default. The backend recomputes the
filter on every request regardless of which client sent it.

## 3. The Free Only path (end-to-end)

```
User toggles "Free Only" in /chat
  → POST /api/v1/chat/stream  { routing_policy: "free_only" }
  → system prompt gains: "Free Only mode is active: you MUST only use free
    providers/models. Never request payment."   (chat_pipeline POLICY_NOTICES)
  → smart_route: candidate list filtered to free_status == "free"
  → provider dispatch: any price-tracked model outside the filter is rejected
  → warning event if the pool is empty:
       {"type":"warning","message":"Free Only mode ... no free model ..."}
```

Even a malicious/forged client payload cannot select a paid model under
`free_only` — the filter lives in the router, server-side.

## 4. Zero-cost demo mode (`LLM_MOCK=1`)

No keys, no credit cards, no network:

```
LLM_MOCK=1 NEXUS_API_TOKEN=dev-token uvicorn main:app --port 8002
```

The mock provider streams a deterministic canned answer through the full
pipeline (request → routing → rtk_stats → content → usage → [DONE]) so the
whole stack — BFF, SSE parsing, chat UI, usage telemetry — can be exercised
for free. This is also how the 21 backend tests run deterministically.

## 5. Free-tier catalog endpoints

| Route | Purpose |
|---|---|
| `GET /api/v1/catalog/free` | The free pool + stats (`count`, tiers) |
| `GET /api/v1/catalog/stats` | Catalog-wide stats |
| `GET /api/v1/models` | Full merged catalog (free/paid flags per model) |

## 6. Estimating savings with RTK

RTK compression reduces the prompt tokens sent to paid providers; each stream
carries `rtk_stats` (`original`, `compressed`) and `usage`
(`estimated_cost_usd`). With `free_only`, RTK still applies to free-tier
providers whose rate-limited free usage benefits from smaller payloads.

Cost caps (`DEFAULT_MAX_DAILY_COST`, `DEFAULT_MAX_MONTHLY_COST`,
`DEFAULT_MAX_REQUEST_COST`) act as the last line of defense for paid paths:
requests over cap are rejected *before* any provider call.

## 7. FAQ

**Q: Free Only turned on, but the answer says it used model X — is X free?**
**A:** Check `/api/v1/catalog/free` contains `provider/X`. The `routing` SSE
event names the model + reason for every answer, so you can always verify.

**Q: What happens when free models are all rate-limited?**
**A:** The provider fallback chain tries other free models; if none respond,
you get an `error` event — never an auto-upgrade to paid under `free_only`.

**Q: Can I try the product without any API key at all?**
**A:** Yes — `LLM_MOCK=1`. The entire UX works end-to-end for free.