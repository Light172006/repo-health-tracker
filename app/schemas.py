from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

NonNegativeInt = Annotated[int, Field(ge=0)]


class RepoCreate(BaseModel):
    owner: Annotated[
        str,
        Field(
            min_length=1,
            max_length=39,
            pattern=r"^[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?$",
        ),
    ]
    name: Annotated[
        str,
        Field(
            min_length=1,
            max_length=100,
            pattern=r"^[a-zA-Z0-9._-]+$",
        ),
    ]

    @field_validator("name")
    @classmethod
    def reject_dot_names(cls, value: str) -> str:
        if value in {".", ".."}:
            raise ValueError("Repository name cannot be '.' or '..'.")
        return value


class SnapshotResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: Annotated[int, Field(gt=0)]
    repo_id: Annotated[int, Field(gt=0)]
    taken_at: datetime
    stars: NonNegativeInt
    forks: NonNegativeInt
    open_issues: NonNegativeInt
    open_prs: NonNegativeInt
    last_push_at: datetime | None


class RepoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: Annotated[int, Field(gt=0)]
    github_id: Annotated[int, Field(gt=0)]
    owner: Annotated[str, Field(min_length=1, max_length=100)]
    name: Annotated[str, Field(min_length=1, max_length=100)]
    created_at: datetime
    last_synced_at: datetime | None


class RepoDetailResponse(RepoResponse):
    latest_snapshot: SnapshotResponse | None = None


class RepoListResponse(BaseModel):
    items: list[RepoResponse]
    total: NonNegativeInt
    limit: Annotated[int, Field(ge=1, le=100)]
    offset: NonNegativeInt


class BulkSyncRepoResult(BaseModel):
    repo_id: Annotated[int, Field(gt=0)]
    owner: Annotated[str, Field(min_length=1, max_length=100)]
    name: Annotated[str, Field(min_length=1, max_length=100)]
    status: Literal["ok", "failed"]
    snapshot_id: Annotated[int, Field(gt=0)] | None = None
    error: str | None = None


class BulkSyncResponse(BaseModel):
    sync_run_id: Annotated[int, Field(gt=0)]
    repos_ok: NonNegativeInt
    repos_failed: NonNegativeInt
    results: list[BulkSyncRepoResult]


class MetricDelta(BaseModel):
    start: NonNegativeInt
    end: NonNegativeInt
    absolute: int
    percent: float | None


class TrendDeltas(BaseModel):
    stars: MetricDelta
    forks: MetricDelta
    open_issues: MetricDelta
    open_prs: MetricDelta


class ScoreComponent(BaseModel):
    points: NonNegativeInt
    max_points: Annotated[int, Field(gt=0)]
    input_value: float | int | None


class HealthScore(BaseModel):
    total: Annotated[int, Field(ge=0, le=100)]
    activity_only: bool
    activity: ScoreComponent
    issue_pressure: ScoreComponent | None
    star_momentum: ScoreComponent | None


class TrendResponse(BaseModel):
    insufficient_data: bool
    days: Annotated[int, Field(ge=1, le=365)]
    snapshot_count: NonNegativeInt
    deltas: TrendDeltas | None
    health_score: HealthScore
