# Deploying NeXusOmni

NeXusOmni is built to run as two independently deployable slices — **backend
(FastAPI)** and **frontend (Next.js)** — with no local-PC dependency.

## Deployment matrix

| Slice | Provider | Config file | Notes |
|---|---|---|---|
| Backend | Render (free) | `backend/render.yaml` | One-click; no disks on free tier — add free Postgres for persistence |
| Backend | Railway / Fly.io / any Docker host | `backend/Dockerfile` | `uvicorn main:app --host 0.0.0.0 --port $PORT` |
| Frontend | Vercel | `vercel.json` + project env | `next` framework auto-detected |
| Frontend | Cloudflare Pages | project settings | same two env vars |
| Local full stack | Docker Compose | `docker-compose.yml` | backend + frontend together |

Both slices share exactly **two** secrets: `NEXUS_API_TOKEN` and, for the frontend,
`NEXUS_BACKEND_URL`. The backend additionally takes provider keys (see
[PROVIDERS.md](PROVIDERS.md)).

## 1. Backend — Render (recommended for the free tier)

1. Push `NeXusOmni` to GitHub (or import the repo).
2. On Render: **New → Blueprint**, select the repo — `backend/render.yaml` is
   picked up automatically (set Blueprint Path to `backend/render.yaml` if
   prompted):
   - `rootDir: backend`, `buildCommand: pip install -r requirements.txt`,
     `startCommand: uvicorn main:app --host 0.0.0.0 --port $PORT`.
   - Health check: `/health`.
3. **Persistence on the free tier**: Render free services cannot mount disks,
   so the Blueprint ships without one. Data handling:
   - Without `DATABASE_URL` → JSON-file store at `DATA_DIR=./data`
     (ephemeral; resets on every redeploy/restart).
   - For free, persistent chats/memory: set `DATABASE_URL` to a free Postgres
     (Neon or Supabase — 0.5 GB tiers are enough) and `KEY_ENCRYPTION_SECRET`
     to a random Fernet key (`python -c "from cryptography.fernet import
     Fernet;print(Fernet.generate_key().decode())"`). The backend then stores
     `chat_messages` + encrypted `api_keys` in Postgres
     (`backend/core/database.py`).
4. Set the secret env vars (bypass Render's default values):
   - `NEXUS_API_TOKEN` — strong random token (also used by the frontend BFF).
   - At least one provider upstream (or `LLM_MOCK=1` for a zero-cost demo).
   - `CORS_ORIGINS` = your frontend origin(s), comma-separated.
5. Note the service URL, e.g. `https://nexus-backend.onrender.com`.

> Railway / Docker: `docker build -t nexus-backend ./backend`, then run with
> `-e NEXUS_API_TOKEN=… -e DATA_DIR=/data -v nexus-data:/data -p 8002:8002`.

## 2. Frontend — Vercel

1. Import the repo in Vercel; framework auto-detected as Next.js
   (`build: node scripts/build/build-next-isolated.mjs`).
2. Add project environment variables:
   - `NEXUS_BACKEND_URL` → `https://nexus-backend.onrender.com`
   - `NEXUS_API_TOKEN` → same token as the backend
3. Optionally set `JWT_SECRET` / `API_KEY_SECRET` (generated automatically on
   first install if absent; the dashboard's `.env` is created on build).
4. Deploy. `vercel.json` adds security headers
   (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`).

> **Serverless streaming note:** Vercel's serverless functions have execution
> limits (Hobby ≈ 10–60s). Long SSE streams may be cut by the platform. For
> long-running chat it's recommended to host the frontend on a VPS/Docker
> (Node ≥ 22.22) or use Vercel's "fluid compute"/Pro plans. The BFF itself
> sets `maxDuration = 300`.

### Cloudflare Pages

Same two env vars; build command `npm run build`. Keep `NEXUS_BACKEND_URL`
internally reachable (or public + token-protected) — the BFF calls it server-side.

## 3. Docker Compose (local full stack)

```bash
cp .env.example .env        # set NEXUS_API_TOKEN (+ LLM_MOCK=1 for demo)
docker compose up --build
# frontend → http://localhost:20128   backend → http://localhost:8002
```

`docker-compose.yml` wires: backend on `:8002` with a named volume (`/data`),
healthcheck, and the frontend with `NEXUS_BACKEND_URL=http://backend:8002`.
The frontend image is built from `frontend/Dockerfile` (standalone server, port
20128 by default).

## 4. Environment reference (root `.env.example`)

| Variable | Slice | Purpose |
|---|---|---|
| `NEXUS_API_TOKEN` | both | Shared bearer token (BFF → backend) |
| `NEXUS_BACKEND_URL` | frontend | Backend base URL reachable from the server |
| `OMNIROUTE_URL` / `OMNIROUTE_API_KEY` | backend | OmniRoute gateway upstream |
| `OPENROUTER_API_KEY` | backend | OpenRouter upstream |
| `LLM_BASE_URL` / `LLM_API_KEY` | backend | Any OpenAI-compatible endpoint |
| `LLM_MOCK` | backend | `1` = zero-cost canned stream, no keys |
| `CORS_ORIGINS` | backend | Comma-separated allowed frontend origins |
| `DATABASE_URL` / `KEY_ENCRYPTION_SECRET` | backend | Optional Postgres + key vault |
| `QDRANT_URL` / `EMBED_MODEL` | backend | Optional vector search / embeddings |
| `DEFAULT_MAX_*_COST` | backend | Cost caps (0 = off) |
| `DATA_DIR` | backend | JSON store root (default `./data`) |

Full backend reference: `backend/.env.example`.

## 5. Post-deploy checklist

- [ ] `GET https://<backend>/api/v1/health` → `200 {"status":"ok"}`
- [ ] `GET https://<backend>/api/v1/models` with `X-Nexus-Key: <token>` → catalog
- [ ] Frontend `/chat` streams an answer (mock mode = instant, no keys)
- [ ] Frontend without a valid token cannot reach any `/api/v1` route
- [ ] Browser DevTools shows **no** `NEXUS_API_TOKEN` anywhere in client code
- [ ] Disk volumes mounted (`DATA_DIR=/data` on Render/Compose) if persistence
      matters
- [ ] `CORS_ORIGINS` lists exactly the frontend origin(s)

## 6. Backend blueprint (`backend/render.yaml`) at a glance

```yaml
services:
  - type: web
    name: nexus-omniroute-backend
    runtime: python
    rootDir: backend
    plan: free
    buildCommand: pip install -r requirements.txt
    startCommand: uvicorn main:app --host 0.0.0.0 --port $PORT
    healthCheckPath: /health
    disk: { name: nexus-data, mountPath: /data, sizeGB: 1 }
```