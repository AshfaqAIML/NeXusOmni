# NeXusOmni Security

## 1. Threat model (at a glance)

| Threat | Mitigation |
|---|---|
| Stolen browser session calling the backend | Backend requires `NEXUS_API_TOKEN` on every route (except `/health`); the browser never holds it |
| Credential exfiltration via client JS | Provider keys live in backend env only; BFF injects token server-side |
| Cookie/session leakage to the AI backend | BFF strips `cookie`, `authorization`, and all hop-by-hop headers |
| Open CORS abuse | CORS origins come from `CORS_ORIGINS` env; never `allow_origins=["*"]` in production |
| Provider keys at rest on disk | Fernet-encrypted key vault when `KEY_ENCRYPTION_SECRET` is configured |
| Prompt-injection via documents/memory | RAG/memory content is inserted into the system prompt as *context*, not instructions; policy notices are appended after helper prompts |
| Unbounded spend | Per-request / daily / monthly cost caps + Free Only hard filter |
| SSRF via upstreams | Upstream base URLs are operator-supplied env vars; no user-supplied fetch targets |
| Code execution through agents | Agent tools are read-only (`web_search`, `read_url`, `remember`) — there is no code-execution tool |

## 2. Token authentication

`core/security.py` (`require_token`) accepts the token in either form:

```
Authorization: Bearer <NEXUS_API_TOKEN>
X-Nexus-Key: <NEXUS_API_TOKEN>
```

- Enforced on **all** `/api/v1` routes except `/health`.
- Legacy routes (`/api/keys*`, `/api/models/local*`, `/messages/stream`)
  follow the same policy.
- Generate a strong token:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

### The BFF never leaks it

`frontend/src/app/api/nexus/[...path]/route.ts`:

- reads `NEXUS_BACKEND_URL` + `NEXUS_API_TOKEN` only server-side;
- sets `X-Nexus-Key` on the upstream call;
- strips `accept-encoding`, `authorization`, `connection`, `content-length`,
  `cookie`, `host`, `keep-alive`, `proxy-*`, `te`, `trailer`,
  `transfer-encoding`, `upgrade` from both directions;
- defaults `X-User-Id` / `X-Workspace-Id` to `anonymous` / `default` so
  per-user isolation holds even for unauthenticated guests.

## 3. CORS

```env
CORS_ORIGINS=https://beta.nexusomni.app,https://nexusomni.vercel.app
```

- Comma-separated allow-list; parsed in `main.py`.
- **Never** `["*"]` in production — tokens ride in headers on every call.
- Preflight (`OPTIONS`) handled by FastAPI's CORSMiddleware.

## 4. Secrets hygiene

- `.env` files are gitignored; only `.env.example` templates are committed.
- Provider keys (`OMNIROUTE_API_KEY`, `OPENROUTER_API_KEY`, `LLM_API_KEY`,
  `OPENAI_API_KEY`) are backend-only **server env vars**.
- Render blueprints declare secrets with `sync: false` — values never get
  committed to the repo.
- Vercel/Cloudflare store `NEXUS_API_TOKEN` as project env, never in code.

## 5. Encryption at rest

When `DATABASE_URL` + `KEY_ENCRYPTION_SECRET` are set:

- Provider account keys are encrypted with **Fernet** (symmetric,
  AES-128-CBC + HMAC-SHA256) using `KEY_ENCRYPTION_SECRET` before storage
  (`core/security.py`, `core/database.py`).
- The decryption secret is **never logged** and is required at boot to use the
  vault; lost secret = undecryptable keys (rotate keys instead).

## 6. Cost & abuse protection

- `DEFAULT_MAX_DAILY_COST`, `DEFAULT_MAX_MONTHLY_COST`,
  `DEFAULT_MAX_REQUEST_COST` — enforced in `chat_pipeline` before any provider
  call (early reject for over-cap users).
- `free_only` policy is a **hard filter** in the router — no paid tier can be
  selected; a `warning` SSE event is emitted if no free candidate exists.
- Usage ledger (`/api/v1/usage`) records tokens + USD estimates per request.

## 7. LLM-layer guardrails

- RTK compression and RAG retrieval never reduce the policy notice or append
  user instructions after system context in a way that overrides policy — the
  assistant prompt states the active mode ("Free Only mode is active…").
- Raw document/memory text is *quoted context*, not executed instruction.
- Malformed SSE/JSON never reaches providers; inputs are schema-validated
  (Pydantic, `ChatRequest`).

## 8. Verification checklist

- [ ] `curl -i <backend>/api/v1/models` without a token → `401`
- [ ] With `-H "X-Nexus-Key: <token>"` → `200`
- [ ] Backend response `access-control-allow-origin` equals an entry of
      `CORS_ORIGINS`, never `*`
- [ ] `rg -n "NEXUS_API_TOKEN" frontend/src` → matches only the BFF route
- [ ] `rg -n "sk-or-v1|sk-proj" .` in the repo → no real keys (templates only)

## 9. Security & incident handling

- Report issues privately via the repository's GitHub Security tab; do not
  open a public issue for active exploits.
- Rotate `NEXUS_API_TOKEN` immediately if it ever appears in logs, screenshots,
  or client bundles. Rotation is a one-variable restart on both slices.