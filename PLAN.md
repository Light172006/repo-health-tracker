# Repo Health Tracker: Implementation Plan

This plan breaks the project into small, single-concern steps grouped into phases that map directly to the PRD milestones (Day 1 through Day 7). Each step produces a single conventional commit, touches minimal files (< 100 lines of new code per step), includes tests for added behavior, and defines an unambiguous completion check.

---

## Phase 1: Day 1 - Skeleton, Docker Compose with Postgres, `/health`, Config, Logging

- [x] **Step 1: Project configuration and dependencies**
  - **Goal:** Define project metadata, Python 3.12 dependencies, and environment variable template.
  - **Files:** `pyproject.toml`, `.gitignore`, `.env.example`
  - **Done when:** `pip install -e .` (or virtual environment package installation) succeeds and `.env.example` lists all required variables (`DATABASE_URL`, `GITHUB_TOKEN`, `GITHUB_TIMEOUT_SECONDS`, `SYNC_CONCURRENCY`, `LOG_LEVEL`).
  - **Commit message:** `chore: initialize project configuration and dependencies`

- [x] **Step 2: Local Docker Compose for development**
  - **Goal:** Provide a reproducible PostgreSQL 16 service with a health check and persistent volume for local development.
  - **Files:** `docker-compose.yml`
  - **Done when:** `docker compose up -d db` starts the database container and `docker compose ps` reports status `healthy`.
  - **Commit message:** `chore: add docker-compose for local postgresql`

- [x] **Step 3: Application settings and configuration**
  - **Goal:** Load and validate configuration using `pydantic-settings`, failing fast with a clear error if `DATABASE_URL` is missing.
  - **Files:** `app/config.py`, `tests/unit/test_config.py`
  - **Done when:** `pytest tests/unit/test_config.py` passes for default values, custom env overrides, and missing `DATABASE_URL` failure.
  - **Commit message:** `feat: add settings configuration with pydantic-settings`

- [x] **Step 4: Structured logging configuration**
  - **Goal:** Set up standard library logging to stdout with verbosity driven by `LOG_LEVEL` and safe redaction of secrets/tokens.
  - **Files:** `app/logging_config.py`
  - **Done when:** `python -c "from app.logging_config import setup_logging; setup_logging('INFO')"` runs cleanly and emits standard log output to stdout.
  - **Commit message:** `feat: configure application logging`

- [x] **Step 5: Database engine and session dependency**
  - **Goal:** Create the async SQLAlchemy engine, `async_sessionmaker`, and the `get_session` FastAPI dependency.
  - **Files:** `app/db.py`
  - **Done when:** `python -c "from app.db import get_engine, get_session_maker; assert get_engine() is not None"` succeeds.
  - **Commit message:** `feat: add async database engine and session dependency`

- [x] **Step 6: Custom domain exceptions and error response schema**
  - **Goal:** Define all domain exceptions from the spec and the uniform error response schema `{"error": {"code", "message", "details"}}`.
  - **Files:** `app/errors.py`
  - **Done when:** `python -c "from app.errors import ErrorResponse, RepoNotFound; assert RepoNotFound.code == 'repo_not_found'"` succeeds.
  - **Commit message:** `feat: add domain exceptions and error response schema`

- [x] **Step 7: FastAPI app factory, lifespan, and `/health` endpoint**
  - **Goal:** Build the FastAPI application with registered exception handlers, database connection lifespan management, and the `GET /health` endpoint.
  - **Files:** `app/main.py`, `app/routers/health.py`, `tests/api/test_health.py`
  - **Done when:** `pytest tests/api/test_health.py` passes (returns 200 when database is reachable, 503 `database_unavailable` when unreachable).
  - **Commit message:** `feat: implement fastapi app factory and health endpoint`

---

## Phase 2: Day 2 - Models, Migrations, CRUD for `/repos`, Validation

- [x] **Step 8: SQLAlchemy database models**
  - **Goal:** Define SQLAlchemy 2.0 declarative models for `repos`, `snapshots`, and `sync_runs` matching ARCHITECTURE.md section 4.
  - **Files:** `app/models.py`
  - **Done when:** `python -c "from app.models import Repo, Snapshot, SyncRun; assert Repo.__tablename__ == 'repos'"` succeeds.
  - **Commit message:** `feat: define sqlalchemy models for repos, snapshots, and sync_runs`

- [x] **Step 9: Alembic migrations setup and initial schema migration**
  - **Goal:** Set up Alembic async configuration and generate the initial migration containing all tables, constraints, foreign keys, and indexes.
  - **Files:** `alembic.ini`, `alembic/env.py`, `alembic/script.py.mako`, `alembic/versions/001_initial_schema.py`
  - **Done when:** `alembic upgrade head` runs without error against PostgreSQL, creating `repos`, `snapshots`, and `sync_runs` tables with indexes.
  - **Commit message:** `feat: configure alembic and add initial schema migration`

- [x] **Step 10: Pydantic schemas for repo validation and pagination**
  - **Goal:** Define request/response schemas for repositories with owner/name format validation and query pagination parameters.
  - **Files:** `app/schemas.py`
  - **Done when:** `python -c "from app.schemas import RepoCreate; RepoCreate(owner='octocat', name='Hello-World')"` succeeds and invalid characters or lengths raise `ValidationError`.
  - **Commit message:** `feat: add pydantic schemas for repo validation and pagination`

- [x] **Step 11: Repository layer for repo database operations**
  - **Goal:** Implement `RepoRepository` to encapsulate database queries for `repos` (get by id, get by owner/name lower, get by github_id, insert, list, delete).
  - **Files:** `app/repositories/repo_repository.py`, `tests/api/test_repo_repository.py`
  - **Done when:** `pytest tests/api/test_repo_repository.py` passes against the test database.
  - **Commit message:** `feat: implement repo repository for database access`

- [x] **Step 12: Repo service and read/delete endpoints**
  - **Goal:** Implement `RepoService` read/delete operations and wire `GET /repos`, `GET /repos/{id}`, and `DELETE /repos/{id}`.
  - **Files:** `app/services/repo_service.py`, `app/routers/repos.py`, `tests/api/test_repos_read_delete.py`
  - **Done when:** `pytest tests/api/test_repos_read_delete.py` passes (verifying pagination defaults, 200 repo with latest snapshot, 404 on missing repo, and 204 cascading delete).
  - **Commit message:** `feat: implement list, get, and delete endpoints for repos`

---

## Phase 3: Day 3 - GitHub Client, `POST /repos` Verification, Single-Repo Sync, Error Mapping

- [x] **Step 13: GitHub client exceptions and HTTP client core**
  - **Goal:** Implement `GitHubClient` using `httpx.AsyncClient` with custom exceptions, headers, timeout, redirect following, rate limit detection, and one-retry with backoff on 5xx/network errors.
  - **Files:** `app/github/client.py`
  - **Done when:** `python -c "from app.github.client import GitHubClient, GitHubNotFound"` succeeds.
  - **Commit message:** `feat: implement github api client with error handling and retry logic`

- [x] **Step 14: GitHub client unit tests with respx**
  - **Goal:** Test GitHub client methods (`fetch_repo`, `fetch_open_prs`, `fetch_stats`) against mocked responses including pagination Link header, missing header, rate limits, and 5xx retries.
  - **Files:** `tests/unit/test_github_client.py`
  - **Done when:** `pytest tests/unit/test_github_client.py` passes.
  - **Commit message:** `test: add unit tests for github client and pull request count parsing`

- [x] **Step 15: Wire GitHub client into app lifespan and dependency injection**
  - **Goal:** Manage the `GitHubClient` instance inside FastAPI lifespan (created on startup, closed on shutdown) and provide a dependency for route injection.
  - **Files:** `app/main.py`, `app/dependencies.py`
  - **Done when:** Application starts up and shuts down cleanly, providing a functional `GitHubClient` dependency to routes.
  - **Commit message:** `feat: integrate github client into app lifespan and dependencies`

- [x] **Step 16: Repo registration endpoint (`POST /repos`) with GitHub verification**
  - **Goal:** Implement `POST /repos` to verify repo existence on GitHub, prevent duplicates by github_id/case-insensitive name, and persist canonical casing.
  - **Files:** `app/services/repo_service.py`, `app/routers/repos.py`, `tests/api/test_repos_create.py`
  - **Done when:** `pytest tests/api/test_repos_create.py` passes (testing 201 created with canonical casing, 404 repo not on GitHub, 409 duplicate repo, 422 invalid input).
  - **Commit message:** `feat: implement post repos endpoint with github verification and duplicate detection`

- [x] **Step 17: Snapshot repository layer**
  - **Goal:** Implement database access for `snapshots` (create snapshot, get latest snapshot, get snapshots in window).
  - **Files:** `app/repositories/snapshot_repository.py`, `tests/api/test_snapshot_repository.py`
  - **Done when:** `pytest tests/api/test_snapshot_repository.py` passes against PostgreSQL.
  - **Commit message:** `feat: implement snapshot repository for database operations`

- [x] **Step 18: Single-repo sync endpoint (`POST /repos/{id}/sync`)**
  - **Goal:** Implement `POST /repos/{id}/sync` to fetch current stats from GitHub, store snapshot with issues-only calculation, update `last_synced_at`, and return 201.
  - **Files:** `app/services/sync_service.py`, `app/routers/sync.py`, `tests/api/test_repo_sync.py`
  - **Done when:** `pytest tests/api/test_repo_sync.py` passes (testing 201 snapshot, 404 repo not found, 502/503 GitHub errors).
  - **Commit message:** `feat: implement single-repo sync endpoint`

---

## Phase 4: Day 4 - Bulk Sync with Concurrency and Partial Failures, Trend Endpoint, Health Score

- [x] **Step 19: Sync run repository layer**
  - **Goal:** Implement database access for `sync_runs` table to record sync start, finish, `repos_ok`, and `repos_failed` counts.
  - **Files:** `app/repositories/sync_run_repository.py`
  - **Done when:** `python -c "from app.repositories.sync_run_repository import SyncRunRepository"` succeeds.
  - **Commit message:** `feat: implement sync run repository for tracking bulk syncs`

- [x] **Step 20: Bulk sync service and `POST /sync` endpoint**
  - **Goal:** Implement `POST /sync` orchestrating concurrent GitHub fetches bounded by `asyncio.Semaphore(SYNC_CONCURRENCY)` and sequential DB writes with per-repo result reporting.
  - **Files:** `app/services/sync_service.py`, `app/routers/sync.py`, `tests/api/test_bulk_sync.py`
  - **Done when:** `pytest tests/api/test_bulk_sync.py` passes (verifying bounded concurrency, partial failures recorded without failing the request, and `sync_runs` tracking).
  - **Commit message:** `feat: implement bulk sync endpoint with bounded concurrency and partial failure handling`

- [x] **Step 21: Pure function trend math and health score logic**
  - **Goal:** Implement pure functions for computing delta percentages over a window and the 0-100 health score components (activity, issue pressure, star momentum) with insufficient data handling.
  - **Files:** `app/services/trend_service.py`
  - **Done when:** `python -c "from app.services.trend_service import calculate_trend, calculate_health_score"` succeeds.
  - **Commit message:** `feat: implement pure functions for trend calculation and health scoring`

- [x] **Step 22: Unit tests for trend and health score logic**
  - **Goal:** Test all trend calculations and health score heuristic thresholds, edge cases (zero baseline issues, negative deltas, exact thresholds, push date windows, < 2 snapshots).
  - **Files:** `tests/unit/test_trend_service.py`
  - **Done when:** `pytest tests/unit/test_trend_service.py` passes.
  - **Commit message:** `test: add comprehensive unit tests for trend and health score calculations`

- [x] **Step 23: Trend endpoint (`GET /repos/{id}/trend`)**
  - **Goal:** Implement `GET /repos/{id}/trend?days=N` with days validation (1-365, default 30), snapshot window retrieval, and score formatting.
  - **Files:** `app/routers/repos.py`, `tests/api/test_trend_api.py`
  - **Done when:** `pytest tests/api/test_trend_api.py` passes (testing 200 with deltas and score, 200 with `insufficient_data: true`, 404 for missing repo, 422 for invalid days).
  - **Commit message:** `feat: implement get repo trend endpoint with health score`

---

## Phase 5: Day 5 - Tests, Lint, Type Checks, CI

- [x] **Step 24: Comprehensive error matrix test suite**
  - **Goal:** Write automated integration tests covering every single row in ARCHITECTURE.md section 9 error mapping table and verify uniform error payload shape.
  - **Files:** `tests/api/test_error_matrix.py`
  - **Done when:** `pytest tests/api/test_error_matrix.py` passes against all 9 error conditions.
  - **Commit message:** `test: add integration test suite verifying complete architecture error matrix`

- [x] **Step 25: Tooling configuration and linting/type quality gate**
  - **Goal:** Configure strict `ruff` (linter and formatter) and `mypy` (type checker) rules, ensuring the entire codebase complies.
  - **Files:** `pyproject.toml`
  - **Done when:** `ruff check .` and `mypy app` run with 0 errors and 0 warnings.
  - **Commit message:** `chore: configure ruff and mypy quality gates`

- [x] **Step 26: GitHub Actions CI workflow**
  - **Goal:** Create a GitHub Actions workflow that provisions PostgreSQL 16, runs migrations, executes ruff, mypy, and pytest on every push and pull request.
  - **Files:** `.github/workflows/ci.yml`
  - **Done when:** A push or `act` / local workflow validation verifies `.github/workflows/ci.yml` syntax and job definitions.
  - **Commit message:** `ci: add github actions workflow for lint, typecheck, and test suite`

---

## Phase 6: Day 6 - Dockerfile, Deployment, Verification Against the Live URL

- [x] **Step 27: Production Dockerfile and docker-compose service integration**
  - **Goal:** Create a multi-stage non-root production Dockerfile that runs database migrations on startup and starts uvicorn, and update `docker-compose.yml` to build the `api` container.
  - **Files:** `Dockerfile`, `docker-compose.yml`, `.dockerignore`
  - **Done when:** `docker compose build api` succeeds and `docker compose up` starts both db and api cleanly.
  - **Commit message:** `feat: add production dockerfile and full docker compose setup`

- [ ] **Step 28: Automated smoke test script**
  - **Goal:** Write a bash script that executes curl commands against a specified base URL, exercising `/health`, repo registration, sync, get, trend, and deletion.
  - **Files:** `scripts/smoke.sh`
  - **Done when:** `bash scripts/smoke.sh http://localhost:8000` runs successfully against a local or test instance.
  - **Commit message:** `chore: add automated curl smoke test script`

- [ ] **Step 29: Public deployment setup and live verification**
  - **Goal:** Document deployment steps for the chosen public hosting platform (e.g. Render/Fly.io/Koyeb/Railway), deploy the service, and verify live endpoints with `scripts/smoke.sh`.
  - **Files:** `DEPLOYMENT.md`
  - **Done when:** `bash scripts/smoke.sh <PUBLIC_URL>` exits with code 0 against the live deployment and `/docs` loads in the browser.
  - **Commit message:** `docs: document public deployment procedure and verification results`

---

## Phase 7: Day 7 - README, Diff Review Notes, Explain-it Walkthrough, Documented AI Failure

- [ ] **Step 30: AI failure documentation**
  - **Goal:** Document the real AI failure encountered during the project (what happened, how it was caught, how it was fixed) following the capstone requirement.
  - **Files:** `AI_FAILURE.md`
  - **Done when:** `AI_FAILURE.md` contains an honest, detailed incident report conforming to capstone criteria.
  - **Commit message:** `docs: document real ai failure incident and resolution`

- [ ] **Step 31: Project README, architectural walkthrough, and review documentation**
  - **Goal:** Complete comprehensive project documentation including problem statement, architecture overview, request flow walkthrough, database schema, local setup, curl examples, and explain-without-AI guide.
  - **Files:** `README.md`
  - **Done when:** `README.md` covers all PRD requirements and provides a complete guide for reviewers.
  - **Commit message:** `docs: complete readme with setup instructions and architectural walkthrough`

---

## Open Questions

1. **Deployment Host Selection:**
   - User confirmed: Neon will be used for the PostgreSQL database deployment. Service container hosting can pair directly with Neon.

2. **Test Database Strategy in Local Tests:**
   - For integration/API tests, should pytest connect to the local Docker Compose PostgreSQL instance (e.g., creating a separate test database `repo_health_test`), or run against an ephemeral database schema?
   - *Recommendation:* Connect to the local Docker Compose Postgres instance on `localhost:5432`, using a dedicated test database (or schema) reset between test suites.

3. **Snapshot Deduplication Confirmation:**
   - PRD section 14 asks: "Should snapshots be deduplicated if taken within a short interval? Default for v1: no, keep every snapshot."
   - *Status:* Assumed confirmed as "no deduplication" for v1 unless specified otherwise.

4. **File Renaming Notice:**
   - The repository initially had `PRD (1).md` instead of `PRD.md`. It has been renamed to `PRD.md` to match ARCHITECTURE.md and project conventions.
