# Deployment Guide

This service runs as a containerized FastAPI application on **Railway** backed by a managed **Neon** PostgreSQL 16 database.

- **Live Base URL:** `https://repo-health-tracker-production.up.railway.app`
- **Interactive OpenAPI Docs:** `https://repo-health-tracker-production.up.railway.app/docs`

---

## 1. Database Setup (Neon)

1. Create a project in the [Neon Console](https://console.neon.tech).
2. Open **Connect** and copy the PostgreSQL connection string:
   ```text
   postgresql://<user>:<password>@<ep-host>.neon.tech/<dbname>?sslmode=require&channel_binding=require
   ```
3. Convert it for SQLAlchemy + `asyncpg` (which uses `+asyncpg` and `ssl=require` instead of `sslmode=` / `channel_binding=`):
   ```text
   postgresql+asyncpg://<user>:<password>@<ep-host>.neon.tech/<dbname>?ssl=require
   ```

---

## 2. Service Setup (Railway)

1. Create a **New Project** → **Deploy from GitHub repo** → select `repo-health-tracker`.
2. Railway automatically builds the root [Dockerfile](Dockerfile), which runs as non-root `appuser` and executes:
   ```sh
   sh -c "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"
   ```
   Leave **Custom Start Command** empty.
3. Configure **Variables**:
   - `DATABASE_URL` *(required)*: converted Neon `postgresql+asyncpg://...?ssl=require` string
   - `GITHUB_TOKEN` *(optional, recommended)*: personal access token to raise GitHub rate limits from 60 to 5,000 req/hr
   - `GITHUB_TIMEOUT_SECONDS`: `10`
   - `SYNC_CONCURRENCY`: `5`
   - `LOG_LEVEL`: `INFO`
4. Under **Settings**:
   - **Networking:** Generate a public domain.
   - **Healthcheck Path:** `/health`.

---

## 3. Live Verification

Verified against the live deployment using [scripts/smoke.sh](scripts/smoke.sh):

```sh
bash scripts/smoke.sh https://repo-health-tracker-production.up.railway.app
```

Observed output:
```text
Running smoke test against https://repo-health-tracker-production.up.railway.app...
GET /health -> HTTP 200
POST /repos -> HTTP 201
Registered repo id=1
POST /repos/1/sync -> HTTP 201
GET /repos/1 -> HTTP 200
GET /repos -> HTTP 200
GET /repos/1/trend?days=30 -> HTTP 200
POST /sync -> HTTP 200
DELETE /repos/1 -> HTTP 204
Smoke test passed!
```

`GET /docs` returned HTTP `200`.

---

## 4. Operational Notes

- **Cold starts / sleep:** Neon serverless compute suspends after inactivity; the first request after idle wake-up may take a few extra seconds (`pool_pre_ping=True` in `app/db.py` handles reconnecting transparently).
- **Rate limits:** Without `GITHUB_TOKEN`, shared cloud egress IPs are capped at 60 GitHub API requests/hour and will return `503 github_rate_limited` with `Retry-After` when exhausted.
