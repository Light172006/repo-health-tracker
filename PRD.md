# Repo Health Tracker: Product Requirements Document

**Project:** Ship It, Level 0 capstone (no-AI REST service)
**Status:** Draft v1
**Stack:** Python, FastAPI, PostgreSQL, Docker, Git, deployed to a public URL

---

## 1. Overview

Repo Health Tracker is a REST service that lets a user register GitHub repositories, take snapshots of their public statistics over time, and query trends and a simple health score. It integrates with the GitHub REST API as its external dependency and stores history in PostgreSQL.

The service contains **no LLM or AI component**. All behavior is deterministic and explainable.

## 2. Problem Statement

GitHub shows a repository's current stars, issues, and PRs, but not how they have changed over time. Anyone who maintains or follows several repositories has no single place to see whether a project is gaining momentum, accumulating unresolved issues, or going quiet.

## 3. Goals

1. Register repositories and verify they exist on GitHub.
2. Record point-in-time snapshots of stars, forks, open issues, open PRs, and last push date.
3. Expose trend data (deltas over a time window) and a transparent health score.
4. Handle every failure path cleanly: validation, missing resources, GitHub errors, unexpected errors.
5. Meet every requirement of the capstone: tests, config via environment variables, logging, Docker, public deployment, clean repo and README.

## 4. Non-Goals

- No user accounts or authentication in v1 (single-tenant, open API).
- No frontend. The OpenAPI docs at `/docs` serve as the UI.
- No private repository support and no GitHub OAuth.
- No webhooks. Data is pulled, not pushed.
- No LLM features of any kind.

## 5. Target Users

- **Primary:** a developer tracking a handful of open-source projects they depend on or contribute to.
- **Secondary (capstone reviewer):** a person who clones the repo, runs it, tests it, calls it over HTTP, and inspects the code.

## 6. User Stories

| ID | As a... | I want to... | So that... |
|---|---|---|---|
| US-1 | user | register a repo by `owner/name` | it is tracked from now on |
| US-2 | user | be told if the repo doesn't exist on GitHub | I don't track typos |
| US-3 | user | list and view tracked repos | I can see what I'm tracking |
| US-4 | user | remove a repo | its data is deleted |
| US-5 | user | take a snapshot on demand | I can see current numbers |
| US-6 | user | sync all repos in one call | I don't repeat requests |
| US-7 | user | see how stars, issues, and PRs changed over N days | I can judge momentum |
| US-8 | user | get a health score with its components | I understand why a repo scores as it does |
| US-9 | reviewer | run the service with one command | I can verify it works |
| US-10 | reviewer | see clear errors and logs | I can judge robustness |

## 7. Functional Requirements

### 7.1 Repository management
- **FR-1** `POST /repos` accepts `{owner, name}`, validates the format, calls GitHub to confirm the repo exists, and stores it with GitHub's canonical casing and stable `github_id`. Returns `201`.
- **FR-2** Registering a repo that is already tracked returns `409`. Matching is case-insensitive and also detected via `github_id` (covers renamed repos).
- **FR-3** `GET /repos` returns a paginated list (`limit` 1-100, default 20; `offset` default 0).
- **FR-4** `GET /repos/{id}` returns repo details and its latest snapshot (or `null` if none).
- **FR-5** `DELETE /repos/{id}` removes the repo and all its snapshots. Returns `204`.

### 7.2 Snapshots and sync
- **FR-6** `POST /repos/{id}/sync` fetches current stats from GitHub and stores a new snapshot. Returns `201` with the snapshot.
- **FR-7** `POST /sync` syncs all tracked repos concurrently (bounded concurrency). It never fails as a whole because one repo failed; it returns per-repo results with `status` of `ok` or `failed` and an error reason.
- **FR-8** Snapshot data: stars, forks, open issues (excluding PRs), open PRs, last push timestamp, and the time the snapshot was taken.
- **FR-9** Every bulk sync is recorded in a `sync_runs` row (start, finish, counts).

### 7.3 Trends and health
- **FR-10** `GET /repos/{id}/trend?days=N` (N from 1 to 365, default 30) compares the earliest snapshot in the window to the latest and returns absolute and percentage deltas.
- **FR-11** If the window contains fewer than two snapshots, return `200` with `insufficient_data: true` and no deltas, not an error.
- **FR-12** The trend response includes a health score (0-100) with each component's points and the input that produced them (see 7.4).

### 7.4 Health score (v1 heuristic)

| Component | Max | Rule |
|---|---|---|
| Activity | 40 | Days since last push: ≤7 → 40, ≤30 → 30, ≤90 → 15, ≤365 → 5, else 0 |
| Issue pressure | 30 | Growth in open issues over the window: ≤0% → 30, ≤10% → 20, ≤25% → 10, else 0 |
| Star momentum | 30 | Star delta over the window: >0 → 30, =0 → 15, <0 → 0 |

When there is insufficient trend data, the issue and star components are `null`, and the score is reported as activity-only with a flag saying so. The formula is a documented heuristic, not a claim about project quality.

### 7.5 Operations
- **FR-13** `GET /health` returns `200` if the app is up and the database is reachable, otherwise `503`.
- **FR-14** OpenAPI docs are served at `/docs`.

## 8. Non-Functional Requirements

| Area | Requirement |
|---|---|
| Validation | All request bodies and query params validated with Pydantic; invalid input returns `422` |
| Error format | All errors return a consistent JSON body: `{"error": {"code", "message", "details?"}}` |
| Configuration | All config from environment variables (`DATABASE_URL`, `GITHUB_TOKEN`, `LOG_LEVEL`, `GITHUB_TIMEOUT_SECONDS`, `SYNC_CONCURRENCY`) |
| Logging | Structured application logs for requests, GitHub calls, sync outcomes, and errors; no secrets in logs |
| Resilience | GitHub timeouts and network errors retried once with backoff; rate limits surfaced, never hidden |
| Performance | Bulk sync of 20 repos completes in under 10 seconds with a token (target, not a hard SLA) |
| Testing | Automated tests for the happy path and every failure path; GitHub mocked in tests |
| Quality gates | `ruff`, `mypy`, `pytest` pass in CI |
| Portability | `docker compose up` runs the full stack locally |
| Security | No secrets in the repo; `.env.example` provided; GitHub token optional |

## 9. External Dependency: GitHub REST API

- Used unauthenticated (60 requests/hour) or with an optional token (5,000 requests/hour).
- Failure modes the service must handle: repo not found (404), rate limited (403 or 429), server errors (5xx), timeouts, DNS or connection failures, and unexpected response shapes.
- Known trap: the repo endpoint's `open_issues_count` **includes pull requests**. The service must derive issues-only as `open_issues_count - open_prs`.

## 10. Success Criteria

Mapped to the capstone checklist:

| Capstone requirement | How this project meets it |
|---|---|
| Full no-AI stack | FastAPI + PostgreSQL + Git + Docker + public deployment, no LLM |
| Realistic domain | Repository monitoring |
| REST endpoints with persistent CRUD | Section 7.1 and 7.2 with Postgres |
| External API integration + async | GitHub client on `httpx.AsyncClient`, concurrent bulk sync |
| Every failure path | Error matrix in ARCHITECTURE.md section 9 |
| Tests, config, logging | pytest suite, pydantic-settings, structured logging |
| Clean repo and README | Defined layout, setup and usage docs |
| Docker and deployment | Dockerfile, Compose, public URL |
| Verified deployed API | `/docs` and a `curl` smoke script run against the live URL |
| Coding agent + diff review | Small commits per agent change, review notes kept |
| Validate generated code | Tests, `mypy`, `ruff`, logs, manual calls |
| Explain without the agent | Written walkthrough of request flow, schema, and error handling |
| Document one AI failure | `AI_FAILURE.md` (what went wrong, how it was caught, the fix) |

## 11. Risks and Mitigations

| Risk | Mitigation |
|---|---|
| GitHub rate limit hit during demo or review | Optional token; clear 503 with `Retry-After`; per-repo failures in bulk sync |
| Free-tier host sleeps or loses its database | Document cold start; pick a host with a persistent free Postgres, or note limits in the README |
| Over-scoping | Non-goals fixed; scheduler and auth are stretch only |
| Agent-generated code the author can't explain | Small diffs, review each one, keep the domain small |

## 12. Milestones

| Day | Deliverable |
|---|---|
| 1 | Skeleton, Docker Compose with Postgres, `/health`, config, logging |
| 2 | Models, migrations, CRUD for `/repos`, validation |
| 3 | GitHub client, `POST /repos` verification, single-repo sync, error mapping |
| 4 | Bulk sync with concurrency and partial failures, trend endpoint, health score |
| 5 | Tests, lint, type checks, CI |
| 6 | Dockerfile, deployment, verification against the live URL |
| 7 | README, diff review notes, explain-it walkthrough, documented AI failure |

## 13. Stretch Goals (only after v1 is deployed)

- Scheduled automatic sync (APScheduler or an external cron calling `POST /sync`)
- API key authentication
- Release frequency and contributor count as extra health components
- Simple HTML chart page for trends

## 14. Open Questions

- Which host for deployment? Check each provider's current free tier for web service and Postgres before Day 6.
- Should snapshots be deduplicated if taken within a short interval? Default for v1: no, keep every snapshot.
