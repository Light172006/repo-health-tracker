# Repo Health Tracker

A deterministic, zero-AI REST service for tracking GitHub repository statistics over time, computing trends across configurable time windows, and scoring repository health transparently.

- **Live Deployment:** `https://repo-health-tracker-production.up.railway.app`
- **Interactive OpenAPI Docs:** `https://repo-health-tracker-production.up.railway.app/docs`

---

## Problem Statement

GitHub displays a repository's current stars, forks, issues, and pull requests, but does not expose how those counts change over time in a single place. Repo Health Tracker solves this by verifying and registering public repositories, recording point-in-time snapshots in PostgreSQL, and exposing deterministic deltas and a transparent 0–100 health score.

---

## Quickstart (One Command)

Run the full stack (PostgreSQL 16 + FastAPI with automatic Alembic migrations):

```sh
docker compose up --build
```

The API listens on `http://localhost:8000` (`http://localhost:8000/docs` for Swagger UI).

### Local Python Setup (Development & Tests)

1. Start PostgreSQL:
   ```sh
   docker compose up -d db
   ```
2. Create a virtual environment and install dependencies:
   ```sh
   python -m venv .venv
   # Windows PowerShell:
   .\.venv\Scripts\Activate.ps1
   # Linux/macOS:
   # source .venv/bin/activate
   pip install -e ".[dev]"
   ```
3. Configure environment variables (see `.env.example`):
   ```sh
   cp .env.example .env
   ```
   Required:
   - `DATABASE_URL` (e.g., `postgresql+asyncpg://postgres:postgres@localhost:5432/repo_health`)
   Optional:
   - `GITHUB_TOKEN` (raises GitHub rate limit from 60 to 5,000 req/hr)
   - `GITHUB_TIMEOUT_SECONDS` (default `10`)
   - `SYNC_CONCURRENCY` (default `5`)
   - `LOG_LEVEL` (default `INFO`)
4. Run migrations and start the server:
   ```sh
   alembic upgrade head
   uvicorn app.main:app --reload
   ```

---

## API Usage (`curl` Examples)

Replace `BASE=http://localhost:8000` with `https://repo-health-tracker-production.up.railway.app` to target the live deployment.

```sh
BASE="http://localhost:8000"

# 1. Health check (200 ok, or 503 if Postgres is unreachable)
curl -sS "$BASE/health"

# 2. Register a public GitHub repo (verifies existence & stores canonical casing)
curl -sS -X POST "$BASE/repos" \
  -H "Content-Type: application/json" \
  -d '{"owner": "octocat", "name": "Hello-World"}'

# 3. List tracked repos (limit 1-100, default 20; offset default 0)
curl -sS "$BASE/repos?limit=20&offset=0"

# 4. Sync a single repo (fetches stats + open PRs, stores issues-only snapshot)
curl -sS -X POST "$BASE/repos/1/sync"

# 5. Get repo details + latest snapshot
curl -sS "$BASE/repos/1"

# 6. Bulk sync all tracked repos (bounded concurrency, partial failure safe)
curl -sS -X POST "$BASE/sync"

# 7. Query N-day trend and health score (days 1-365, default 30)
curl -sS "$BASE/repos/1/trend?days=30"

# 8. Delete repo and cascade-delete all snapshots
curl -sS -X DELETE "$BASE/repos/1" -i
```

---

## Health Score Heuristic (v1)

The health score (`0–100`) is purely deterministic and broken down by component in every `/repos/{id}/trend` response:

| Component | Max Points | Rule |
|---|---|---|
| **Activity** | 40 | Days since last push (`pushed_at`): `≤7` → 40, `≤30` → 30, `≤90` → 15, `≤365` → 5, else `0` |
| **Issue pressure** | 30 | Open-issues growth over the window: `≤0%` → 30, `≤10%` → 20, `≤25%` → 10, else `0` |
| **Star momentum** | 30 | Star delta over the window: `>0` → 30, `=0` → 15, `<0` → 0 |

When fewer than two snapshots exist in the requested window, the API still returns `200 OK` with `insufficient_data: true`, `deltas: null`, `activity_only: true`, and `issue_pressure: null` / `star_momentum: null`.

---

## Architecture Walkthrough ("Explain Without the Agent")

### 1. Four-Layer Request Flow
Every request passes through four strictly separated layers:

1. **Routers (`app/routers/`):** Parse path/query/body inputs with Pydantic and FastAPI dependencies (`get_session`, `get_github_client`, `get_settings`), then return serialized response schemas. No SQL or business rules live here.
2. **Services (`app/services/`):**
   - `RepoService`: Orchestrates repo registration (GitHub lookup → duplicate checks → insert), reads, deletes, and window trend queries.
   - `SyncService`: Orchestrates single and bulk syncs.
   - `trend_service.py`: Pure, I/O-free functions (`calculate_trend`, `calculate_health_score`) operating on snapshots and timestamps.
3. **Repositories (`app/repositories/`):** `RepoRepository`, `SnapshotRepository`, and `SyncRunRepository` are the only modules executing SQLAlchemy queries. They `flush()` changes so the service layer controls `commit()` boundaries.
4. **GitHub Client (`app/github/client.py`):** Wraps a single `httpx.AsyncClient` managed in FastAPI's `lifespan` (`app/main.py`). Validates responses with strict Pydantic schemas (`GitHubRepo`), retries once on timeouts/network/5xx errors, never retries 4xx, and converts GitHub rate limits (`429` or `403` with `X-RateLimit-Remaining: 0`) into `GitHubRateLimited`.

### 2. Why `open_issues_count - open_prs`?
GitHub's `GET /repos/{owner}/{name}` endpoint returns `open_issues_count`, which **includes open pull requests**. To store issues-only counts, `GitHubClient.fetch_stats` makes a second tiny request to `GET /repos/{owner}/{name}/pulls?state=open&per_page=1` and reads the `Link` header's `rel="last"` page number (or `len(body)` if unpaginated) as `open_prs`, then computes `max(0, open_issues_count - open_prs)` once at fetch time.

### 3. Why Bulk Sync Runs Network Concurrently and DB Writes Sequentially
In `POST /sync`, `SyncService.sync_all` bounds concurrent GitHub calls using `asyncio.Semaphore(SYNC_CONCURRENCY)` inside `asyncio.gather`. Each `fetch_one` task catches `GitHubError` locally so one failing or rate-limited repo never cancels the others. Because SQLAlchemy's `AsyncSession` is not safe for concurrent use across tasks, all snapshot inserts and `last_synced_at` updates run sequentially on one session afterward, followed by updating the `sync_runs` audit row and committing once.

### 4. Database Schema (`alembic/versions/031b4aa88812_initial_schema.py`)
- **`repos`**: Tracks `github_id` (unique across renames), canonical `owner`/`name`, `created_at`, `last_synced_at`, plus a functional unique index `uq_repos_owner_name_lower` on `(lower(owner), lower(name))`.
- **`snapshots`**: Stores `repo_id` (`ON DELETE CASCADE`), `taken_at`, non-negative `stars`, `forks`, `open_issues`, `open_prs` (enforced via `CHECK >= 0`), and `last_push_at`, indexed by `(repo_id, taken_at DESC)`.
- **`sync_runs`**: Audits every `POST /sync` call with `started_at`, `finished_at`, `repos_ok`, and `repos_failed`.

### 5. Uniform Error Handling
Global exception handlers in `app/main.py` map domain and GitHub errors into `{"error": {"code", "message", "details"}}` without leaking secrets or stack traces:
- `422 validation_error` (`RequestValidationError`)
- `404 repo_not_found` (`RepoNotFound`) / `404 github_repo_not_found` (`RepoNotOnGitHub`)
- `409 repo_already_tracked` (`RepoAlreadyTracked`)
- `503 github_rate_limited` + `Retry-After` (`GitHubRateLimited`) / `503 database_unavailable` (`/health`)
- `502 github_unavailable` (`GitHubUnavailable`) / `502 github_bad_response` (`GitHubBadResponse`)
- `500 internal_error` (fallback `Exception`, full traceback logged to stdout only)

---

## Quality Checks & Smoke Test

```sh
ruff check .
mypy app tests
pytest tests/ -v
bash scripts/smoke.sh https://repo-health-tracker-production.up.railway.app
```

GitHub Actions CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs `ruff check .`, `mypy app tests`, `alembic upgrade head`, and `pytest tests/ -v` against PostgreSQL 16 on every push and pull request.

---

## Deployment (Railway + Neon)

- Deployed using the root [Dockerfile](Dockerfile) (`alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}`) on **Railway**, backed by **Neon** PostgreSQL 16.
- Neon's connection string must use the `postgresql+asyncpg://` driver prefix and `?ssl=require` (in place of `?sslmode=require&channel_binding=require`).
