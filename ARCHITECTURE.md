# Repo Health Tracker: Architecture

Companion to `PRD.md`. This document describes how the service is built.

---

## 1. System Overview

```mermaid
flowchart LR
    Client[Client: curl / OpenAPI docs] -->|HTTP| API[FastAPI app]
    API --> Routers[Routers]
    Routers --> Services[Service layer]
    Services --> Repo[Repositories / DB access]
    Services --> GH[GitHub client]
    Repo -->|SQLAlchemy async| PG[(PostgreSQL)]
    GH -->|httpx async| GitHub[(GitHub REST API)]
```

A request flows through four layers:

1. **Routers** handle HTTP: parse, validate, call a service, shape the response.
2. **Services** hold business logic (sync orchestration, trend math, health score).
3. **Repositories** are the only code that talks to the database.
4. **GitHub client** is the only code that talks to GitHub.

Keeping these separate means the service layer can be unit tested with the GitHub client and DB faked.

## 2. Tech Stack

| Concern | Choice | Why |
|---|---|---|
| Language | Python 3.12 | Required by the capstone |
| Web framework | FastAPI | Async, built-in validation, automatic OpenAPI |
| Database | PostgreSQL 16 | Required; good fit for time-series-like snapshots |
| ORM | SQLAlchemy 2.0 (async) + asyncpg | Typed, async end to end |
| Migrations | Alembic | Versioned schema changes |
| HTTP client | httpx `AsyncClient` | Async, timeouts, easy to mock with `respx` |
| Config | pydantic-settings | Typed env var config |
| Tests | pytest, pytest-asyncio, respx | Async tests with mocked GitHub |
| Lint / types | ruff, mypy | Quality gates |
| Packaging | Docker, Docker Compose | Reproducible run and deploy |
| CI | GitHub Actions | Runs lint, types, tests on every push |

## 3. Project Structure

```
repo-health-tracker/
├── app/
│   ├── main.py              # app factory, lifespan, exception handlers
│   ├── config.py            # Settings (pydantic-settings)
│   ├── logging_config.py    # logging setup
│   ├── db.py                # engine, session factory, get_session dependency
│   ├── errors.py            # custom exceptions and error response model
│   ├── models.py            # SQLAlchemy models
│   ├── schemas.py           # Pydantic request/response schemas
│   ├── routers/
│   │   ├── repos.py         # /repos endpoints
│   │   ├── sync.py          # /sync endpoints
│   │   └── health.py        # /health
│   ├── services/
│   │   ├── repo_service.py  # register, list, delete
│   │   ├── sync_service.py  # single and bulk sync
│   │   └── trend_service.py # deltas and health score (pure functions)
│   ├── repositories/
│   │   ├── repo_repository.py
│   │   └── snapshot_repository.py
│   └── github/
│       └── client.py        # GitHubClient, GitHub-specific errors
├── alembic/                 # migrations
├── tests/
│   ├── unit/                # trend and score functions
│   └── api/                 # TestClient + mocked GitHub + test DB
├── scripts/
│   └── smoke.sh             # curl checks against a base URL
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
├── .env.example
├── .github/workflows/ci.yml
├── README.md
├── PRD.md
├── ARCHITECTURE.md
└── AI_FAILURE.md            # the documented AI failure (written during the build)
```

## 4. Data Model

```sql
CREATE TABLE repos (
    id              BIGSERIAL PRIMARY KEY,
    github_id       BIGINT       NOT NULL UNIQUE,   -- stable across renames
    owner           VARCHAR(100) NOT NULL,          -- canonical casing from GitHub
    name            VARCHAR(100) NOT NULL,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    last_synced_at  TIMESTAMPTZ
);
CREATE UNIQUE INDEX uq_repos_owner_name_lower
    ON repos (lower(owner), lower(name));

CREATE TABLE snapshots (
    id            BIGSERIAL PRIMARY KEY,
    repo_id       BIGINT      NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
    taken_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    stars         INTEGER     NOT NULL CHECK (stars >= 0),
    forks         INTEGER     NOT NULL CHECK (forks >= 0),
    open_issues   INTEGER     NOT NULL CHECK (open_issues >= 0),  -- excludes PRs
    open_prs      INTEGER     NOT NULL CHECK (open_prs >= 0),
    last_push_at  TIMESTAMPTZ
);
CREATE INDEX ix_snapshots_repo_taken ON snapshots (repo_id, taken_at DESC);

CREATE TABLE sync_runs (
    id            BIGSERIAL PRIMARY KEY,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at   TIMESTAMPTZ,
    repos_ok      INTEGER NOT NULL DEFAULT 0,
    repos_failed  INTEGER NOT NULL DEFAULT 0
);
```

Design notes:
- `github_id` prevents duplicates when a repo is renamed or registered with different casing.
- The `(repo_id, taken_at DESC)` index serves both "latest snapshot" and "snapshots in window" queries.
- `ON DELETE CASCADE` makes `DELETE /repos/{id}` a single statement.
- `open_issues` is stored **issues-only**. The subtraction happens once, at fetch time.

## 5. API Contract

| Method | Path | Success | Errors |
|---|---|---|---|
| POST | `/repos` | 201 repo | 404 not on GitHub, 409 duplicate, 422 invalid, 502/503 GitHub |
| GET | `/repos` | 200 list | 422 bad pagination |
| GET | `/repos/{id}` | 200 repo + latest snapshot | 404 |
| DELETE | `/repos/{id}` | 204 | 404 |
| POST | `/repos/{id}/sync` | 201 snapshot | 404, 502, 503 |
| POST | `/sync` | 200 per-repo results | 500 only on unexpected failure |
| GET | `/repos/{id}/trend?days=N` | 200 trend + score | 404, 422 |
| GET | `/health` | 200 | 503 DB unreachable |

Error body shape (all non-2xx responses):

```json
{
  "error": {
    "code": "repo_not_found",
    "message": "Repository octocat/nope does not exist on GitHub.",
    "details": null
  }
}
```

## 6. GitHub Integration

### 6.1 Calls per sync (one repo)

| Purpose | Request | Fields used |
|---|---|---|
| Core stats | `GET /repos/{owner}/{name}` | `id`, `owner.login`, `name`, `stargazers_count`, `forks_count`, `open_issues_count`, `pushed_at` |
| Open PR count | `GET /repos/{owner}/{name}/pulls?state=open&per_page=1` | `Link` header's `last` page number, or `len(body)` if there is no `Link` header |

**Issues-only count:** `open_issues = open_issues_count - open_prs`. GitHub's `open_issues_count` includes PRs, so using it directly would overcount issues.

The `per_page=1` pagination trick returns the PR count from one small request and avoids the stricter search API rate limit.

### 6.2 Client behavior
- One shared `httpx.AsyncClient`, created at app startup and closed at shutdown (FastAPI lifespan).
- Timeout configured from settings (default 10 seconds).
- Headers: `Accept: application/vnd.github+json`, `User-Agent` set, and `Authorization: Bearer ...` only if `GITHUB_TOKEN` is set.
- Redirects followed (renamed repos return 301). The canonical `owner/name` comes from the response body.
- One retry with short backoff on timeouts, connection errors, and 5xx. No retry on 4xx.
- Rate limit detection: status 429, or 403 with `X-RateLimit-Remaining: 0`. The client raises `GitHubRateLimited` carrying the reset time from `X-RateLimit-Reset`.
- Response parsing is defensive: a missing or wrongly typed field raises `GitHubBadResponse`, which maps to 502.

### 6.3 GitHub client exceptions

```
GitHubError
├── GitHubNotFound        (404)
├── GitHubRateLimited     (429 / 403 with remaining=0)
├── GitHubUnavailable     (timeouts, connection errors, 5xx after retry)
└── GitHubBadResponse     (unexpected shape)
```

## 7. Key Flows

### 7.1 Register a repo (`POST /repos`)

1. Pydantic validates `owner` and `name` (GitHub-legal characters, length limits).
2. Service calls GitHub `GET /repos/{owner}/{name}`.
3. On 404 → raise `RepoNotOnGitHub` (404). On other GitHub errors → mapped per section 9.
4. Check `github_id` and lowercase `(owner, name)` for existing rows → raise `RepoAlreadyTracked` (409).
5. Insert row using GitHub's canonical casing. Return `201`.
6. The unique constraints are the final guard: a race that slips past step 4 triggers an `IntegrityError`, which is caught and mapped to 409.

### 7.2 Bulk sync (`POST /sync`)

```
load all repos (one session, one query)
create sync_runs row
semaphore = Semaphore(SYNC_CONCURRENCY)

async def fetch_one(repo):
    async with semaphore:
        try:    return (repo, await github.fetch_stats(repo), None)
        except GitHubError as e: return (repo, None, e)

results = await asyncio.gather(*(fetch_one(r) for r in repos))

for repo, stats, err in results:       # sequential DB writes
    if err: record failure
    else:   insert snapshot, update last_synced_at
update sync_runs (finished_at, counts); commit
return per-repo results
```

Design choices:
- **Network calls are concurrent; database writes are sequential.** An `AsyncSession` is not safe for concurrent use, so each fetch is independent of the session and writes happen afterward on one session.
- The semaphore protects both GitHub's rate limits and the host.
- A `GitHubRateLimited` on one repo does not stop others; it is recorded as that repo's failure.
- `gather` is used with errors captured inside `fetch_one`, so one failure cannot cancel the rest.

### 7.3 Trend (`GET /repos/{id}/trend`)

1. Load the repo (404 if missing).
2. Load snapshots where `taken_at >= now() - days`, ordered by time.
3. If fewer than 2 → return `insufficient_data: true`.
4. Compute deltas between first and last snapshot (pure function).
5. Compute the health score from deltas and `last_push_at` (pure function).
6. Return deltas, score, and score components.

Trend and score logic lives in `trend_service.py` as pure functions with no I/O, which makes them fully unit-testable.

## 8. Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | (required) | `postgresql+asyncpg://user:pass@host:5432/db` |
| `GITHUB_TOKEN` | unset | Optional; raises rate limit to 5,000/hour |
| `GITHUB_TIMEOUT_SECONDS` | `10` | Per-request timeout |
| `SYNC_CONCURRENCY` | `5` | Max parallel GitHub calls in bulk sync |
| `LOG_LEVEL` | `INFO` | Logging verbosity |

`.env.example` documents all of these. `.env` is git-ignored. The app fails fast at startup with a clear message if `DATABASE_URL` is missing.

## 9. Error Handling

Application exceptions are mapped to HTTP responses by handlers registered in `main.py`.

| Situation | Exception | HTTP | Code |
|---|---|---|---|
| Invalid body, params, or path | `RequestValidationError` | 422 | `validation_error` |
| Repo ID not tracked | `RepoNotFound` | 404 | `repo_not_found` |
| Repo not on GitHub | `RepoNotOnGitHub` | 404 | `github_repo_not_found` |
| Repo already tracked | `RepoAlreadyTracked` | 409 | `repo_already_tracked` |
| GitHub rate limited | `GitHubRateLimited` | 503 + `Retry-After` | `github_rate_limited` |
| GitHub timeout / network / 5xx | `GitHubUnavailable` | 502 | `github_unavailable` |
| GitHub bad response shape | `GitHubBadResponse` | 502 | `github_bad_response` |
| DB unreachable on `/health` | n/a | 503 | `database_unavailable` |
| Anything else | `Exception` | 500 | `internal_error` |

Rules:
- The generic 500 handler logs the full traceback and returns a safe message with no internals.
- In bulk sync, GitHub errors become per-repo failure entries in the response, not HTTP errors.
- Error responses never include secrets, SQL, or stack traces.

## 10. Logging

- Standard library `logging`, configured once at startup, output to stdout (container-friendly).
- Log: each request (method, path, status, duration), each GitHub call (endpoint, status, duration, rate limit remaining), each sync run summary, and all handled and unhandled errors.
- Never log the `GITHUB_TOKEN`, the `Authorization` header, or full connection strings.

## 11. Testing Strategy

| Layer | Tooling | What it covers |
|---|---|---|
| Unit | pytest | Trend deltas, health score thresholds, edge cases (zero baseline, negative deltas, no data) |
| API | `httpx.AsyncClient` against the app, `respx` for GitHub, real Postgres test DB | Every endpoint, happy path |
| Failure paths | Same as API tests | One test per row of the error table in section 9 |
| Concurrency | API test with mixed success and failure responses | Bulk sync returns partial results and still commits successes |

Specific cases that must exist:
- PR count derived from the `Link` header and from a single-page response with no header
- `open_issues` stored as issues-only
- Duplicate registration with different casing returns 409
- Rate limit during bulk sync affects only the affected repos
- Deleting a repo cascades to snapshots

CI runs `ruff check`, `mypy`, and `pytest` on every push.

## 12. Deployment

- **Dockerfile:** slim Python base, install dependencies, copy app, run as a non-root user. Start command runs `alembic upgrade head` and then `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
- **docker-compose.yml:** `api` and `db` services, a named volume for Postgres data, health check on `db`, `api` waits for it.
- **Public deployment:** one managed host with a Postgres add-on. Choose after checking current free tiers (see PRD open questions). Set `DATABASE_URL` and optionally `GITHUB_TOKEN` as host environment variables.
- **Verification:** `scripts/smoke.sh <BASE_URL>` registers a known public repo, syncs it, fetches it, and checks the trend endpoint. Also open `<BASE_URL>/docs` and exercise the endpoints there.

## 13. Decision Log

| Decision | Alternative | Reason |
|---|---|---|
| Async SQLAlchemy + asyncpg | Sync SQLAlchemy | Consistent async stack; sessions are only used sequentially so complexity stays low |
| Network concurrent, DB writes sequential | Concurrent writes with a session per task | Simpler, no session-sharing bugs, writes are cheap |
| `pulls?per_page=1` for PR count | Search API | Avoids the stricter search rate limit |
| Store `github_id` | Unique on `(owner, name)` only | Survives renames and casing differences |
| Pure-function trend and score logic | Logic inside routes | Unit-testable without a DB or HTTP |
| Per-repo results in bulk sync | Fail the whole request | One bad repo must not block the rest |
| Manual sync only in v1 | Built-in scheduler | Keeps scope small; scheduler is a stretch goal |
