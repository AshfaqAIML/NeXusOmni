# Troubleshooting

Symptom → cause → fix. Start with the quick matrix, then read the sections that
match. Verified against the local stack (mock mode) and the cloud deployment.

## Quick matrix

| Symptom | Likely cause | Fix |
|---|---|---|
| `401` on every `/api/v1` call | Wrong/missing token | Set `NEXUS_API_TOKEN` identically in backend env **and** frontend BFF env |
| Chat shows "Backend unreachable" (502) | `NEXUS_BACKEND_URL` wrong or backend down | Health-check; fix URL |
| Stream stalls after the first lines | Serverless execution limit | Host frontend on VPS/Docker or use a plan with longer functions (see DEPLOYMENT.md) |
| "Free Only … no free model" warning | No free candidate for the request | Check `/api/v1/catalog/free`; try a different capability filter |
| Empty models dropdown | Backend catalog call failing silently | Check backend log; `GET /api/v1/models` with curl |
| Chat says "error" immediately after "routing" | Provider key invalid/expired | Verify key env; `POST /keys/test`; check provider status page |
| History sidebar won't load chats | `/chats` failing (auth/network) | curl `GET /api/v1/chats` with `X-Nexus-Key` |
| Frontend build OOM / killed | webpack workers exhaust RAM | Close heavy apps; retry; use `next build` without workers if needed |
| Icons render as literal text | Icon font missing | `npm install` (self-hosted `material-symbols`) — never depends on Google Fonts CDN |
| Dark mode colors look off | Stale CSS cache | Hard refresh (`Ctrl+Shift+R`) after rebrand |
| Memory/knowledge toggles have no effect | Feature off or stores empty | Enable server-side; if `memory_enabled` off nothing retrieves; check `/memory`, `/knowledge` |
| `uvicorn` won't start on 8002 | Port already in use | `--port 8010` or kill the stale process |

## 1. Authentication failures

```
{"detail":"Not authenticated"}
```

- Backend started without `NEXUS_API_TOKEN` **and** your call lacks a token.
- The BFF injects `X-Nexus-Key` from its *own* env — a mismatch between the two
  slices produces 401s from the frontend but working curl calls.
  Fix: use the same value in both places, then **restart the frontend dev
  server** (env is read at boot).

## 2. Streaming issues

**Symptom:** partial answer, then silence. **Cause:** SSE frames split across
network packets. The frontend parses per frame (`\n\n` boundaries), which is
correct — the more common culprit is a platform limit:

- Vercel Hobby/Pro serverless execution limit. Move the frontend to a VPS or
  use a compute plan with longer limits (BFF declares `maxDuration = 300`).
- Behind a proxy that buffers (`nginx` without `X-Accel-Buffering: no`).
  No such buffering exists in NeXusOmni itself — responses stream directly.

**Verify end-to-end without the frontend:**

```bash
curl -N -X POST http://localhost:8002/api/v1/chat/stream \
  -H "Content-Type: application/json" -H "X-Nexus-Key: dev-token" \
  -d '{"content":"hi"}'
```

Expect ordered frames: `request → routing → rtk_stats → content* → usage →
[DONE]`. If this works but the UI stalls, the issue is between the browser and
the backend (BFF env, platform limits).

## 3. Free Only / routing surprises

- The `routing` event carries `model` + `reason` for every answer — read it.
- Free classification comes from **pricing data**, not a hardcoded list. If a
  model you expect to be free shows as paid, its price hasn't been registered:
  add it to `core/model_registry.py` pricing or verify via `/catalog/free`.
- `free_only` + an empty free pool = warning event + failed request by design
  (never a silent upgrade to paid).

## 4. Provider connection problems

| Test | Failure | Fix |
|---|---|---|
| `/api/v1/health` | 200 | backend up — move on |
| `/api/v1/models` | 401 | token — see §1 |
| `/api/v1/models` | catalog missing gateway models | `OMNIROUTE_URL` unreachable/wrong key; registry models still listed |
| `/keys/test` | sanitized error | key expired/quota → rotate key |

Provider keys are backend-only. A `401` *from the upstream* surfaces as an
`error` event with a sanitized message — never stack traces or raw upstream
bodies (see SECURITY.md).

## 5. Frontend build & dev

- `npm run build` is slow (10–25 min) and memory-hungry. If it dies with an
  OOM or "JavaScript heap out of memory", close other apps and retry; the
  build script already runs Node with a large heap (`--max-old-space-size=8192`).
- `.env` is auto-generated on `npm install` (JWT/API secrets) — keep it local.
- `npm run typecheck:core` must be clean; if you changed sidebar entries, the
  `SidebarItemId` union in `sidebarVisibility/types.ts` must include new ids.
- Lint: `npx eslint <files>` on changed files; the repo's full lint passes
  with pre-existing suppressions — do not add new violations.

## 6. Storage & persistence

- Default JSON store lives under `DATA_DIR` (default `./data`) as per-user
  folders (`{user}/{chats,memory,knowledge,usage}`). Deleting that folder
  clears history — back it up or mount a volume (Render disk `/data`, compose
  `nexus-data`).
- Missing Postgres tables? `core/database.py` creates schema on first boot with
  `DATABASE_URL` set; if you previously booted without it, restart once more.
- Fernet vault: keys are encrypted with `KEY_ENCRYPTION_SECRET` — changing the
  secret orphans previously stored keys (Keys API will fail to decrypt).

## 7. Migrating between hosts

- Move `DATA_DIR` contents as-is (JSON files are portable).
- Keep `NEXUS_API_TOKEN` identical across slices.
- Update `CORS_ORIGINS` to the new frontend origin.
- Health-check tab: `/health`; full API docs: `/docs`.