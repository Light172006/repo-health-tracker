# Documented AI Failure

This log documents a real failure mode encountered while building Repo Health Tracker with an AI coding agent, as required by the Ship It Level 0 capstone.

---

## Incident: Reinventing Validation & Duplicating Data Models with Dataclasses (Steps 13 & 21)

### What Went Wrong
Twice during implementation, the agent ignored existing Pydantic tooling and wrote redundant data structures and manual validation code:

1. **Step 13 (`app/github/client.py`):** To parse GitHub's repository JSON defensively, the agent initially created custom `@dataclass` types (`GitHubRepoInfo`, `GitHubRepoStats`) paired with ~50 lines of handwritten type-checking helpers (`_require_non_neg_int`, `_require_non_empty_str`, `_parse_optional_datetime`) instead of letting Pydantic validate the JSON payload directly.
2. **Step 21 (`app/services/trend_service.py`):** When implementing the pure-function trend and health score calculations, the agent again introduced five `@dataclass(frozen=True)` classes (`MetricDelta`, `TrendDeltas`, `ScoreComponent`, `HealthScore`, `TrendResult`) inside `trend_service.py`. Because FastAPI's `GET /repos/{id}/trend` endpoint (Step 23) still needed Pydantic response models in `app/schemas.py`, this design would have duplicated all five classes and skipped Pydantic constraints (such as `0 <= total <= 100` and `1 <= days <= 365`).

### How It Was Caught
Both mistakes were caught during **human diff review** before committing each step:
- On Step 13, the reviewer asked why new dataclass types and custom validators were introduced instead of using Pydantic models.
- On Step 21, the reviewer again flagged the dataclasses in `app/services/trend_service.py` and asked why Pydantic validation was not used.

Because each step was kept small and committed only after explicit review, the design drift was caught immediately before spreading into the router and test suite.

### How It Was Fixed
1. **In `app/github/client.py` (Step 13):** Replaced the manual `_require_*` validation helpers and `GitHubRepoInfo` dataclass with strict Pydantic models (`GitHubOwner`, `GitHubRepo`, `GitHubRepoStats`) and `GitHubRepo.model_validate_json(response.content)`, catching `ValidationError` and mapping it to `GitHubBadResponse`. This removed ~50 lines of custom parsing code.
2. **In `app/schemas.py` and `app/services/trend_service.py` (Step 21):** Moved `MetricDelta`, `TrendDeltas`, `ScoreComponent`, `HealthScore`, and `TrendResponse` into `app/schemas.py` as Pydantic `BaseModel` classes with explicit `Field` bounds (`total: ge=0, le=100`, `days: ge=1, le=365`, `points >= 0`), and updated `trend_service.py` to return those validated schemas directly.

### Key Takeaway
Even when instructed to avoid speculative abstractions and reuse framework validation, an AI agent can fall back to writing boilerplate dataclasses and manual checks—especially when optimizing for "pure" separation of layers. Reviewing small, single-concern diffs before committing caught the duplication early and kept the codebase smaller and consistent.
