from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Protocol

from app.schemas import (
    HealthScore,
    MetricDelta,
    ScoreComponent,
    TrendDeltas,
    TrendResponse,
)


class SnapshotPoint(Protocol):
    stars: int
    forks: int
    open_issues: int
    open_prs: int
    last_push_at: datetime | None


def _compute_delta(start: int, end: int) -> MetricDelta:
    absolute = end - start
    if start == 0:
        percent = 0.0 if end == 0 else None
    else:
        percent = round((absolute / start) * 100.0, 2)
    return MetricDelta(start=start, end=end, absolute=absolute, percent=percent)


def _score_activity(last_push_at: datetime | None, now: datetime) -> ScoreComponent:
    if last_push_at is None:
        return ScoreComponent(points=0, max_points=40, input_value=None)

    days_since_push = round(max(0.0, (now - last_push_at).total_seconds() / 86400.0), 2)
    if days_since_push <= 7:
        points = 40
    elif days_since_push <= 30:
        points = 30
    elif days_since_push <= 90:
        points = 15
    elif days_since_push <= 365:
        points = 5
    else:
        points = 0
    return ScoreComponent(points=points, max_points=40, input_value=days_since_push)


def _score_issue_pressure(issue_delta: MetricDelta) -> ScoreComponent:
    pct = issue_delta.percent
    if pct is None:
        # Baseline of 0 open issues grew to > 0 issues (unbounded % growth).
        points = 0
    elif pct <= 0:
        points = 30
    elif pct <= 10:
        points = 20
    elif pct <= 25:
        points = 10
    else:
        points = 0
    return ScoreComponent(points=points, max_points=30, input_value=pct)


def _score_star_momentum(star_delta: int) -> ScoreComponent:
    if star_delta > 0:
        points = 30
    elif star_delta == 0:
        points = 15
    else:
        points = 0
    return ScoreComponent(points=points, max_points=30, input_value=star_delta)


def calculate_health_score(
    last_push_at: datetime | None,
    deltas: TrendDeltas | None,
    now: datetime | None = None,
) -> HealthScore:
    current_time = now if now is not None else datetime.now(UTC)
    activity = _score_activity(last_push_at, current_time)

    if deltas is None:
        return HealthScore(
            total=activity.points,
            activity_only=True,
            activity=activity,
            issue_pressure=None,
            star_momentum=None,
        )

    issue_pressure = _score_issue_pressure(deltas.open_issues)
    star_momentum = _score_star_momentum(deltas.stars.absolute)
    total = activity.points + issue_pressure.points + star_momentum.points
    return HealthScore(
        total=total,
        activity_only=False,
        activity=activity,
        issue_pressure=issue_pressure,
        star_momentum=star_momentum,
    )


def calculate_trend(
    snapshots: Sequence[SnapshotPoint],
    days: int,
    now: datetime | None = None,
) -> TrendResponse:
    current_time = now if now is not None else datetime.now(UTC)

    if len(snapshots) < 2:
        last_push_at = snapshots[-1].last_push_at if snapshots else None
        return TrendResponse(
            insufficient_data=True,
            days=days,
            snapshot_count=len(snapshots),
            deltas=None,
            health_score=calculate_health_score(last_push_at, None, current_time),
        )

    first = snapshots[0]
    last = snapshots[-1]
    deltas = TrendDeltas(
        stars=_compute_delta(first.stars, last.stars),
        forks=_compute_delta(first.forks, last.forks),
        open_issues=_compute_delta(first.open_issues, last.open_issues),
        open_prs=_compute_delta(first.open_prs, last.open_prs),
    )
    score = calculate_health_score(last.last_push_at, deltas, current_time)
    return TrendResponse(
        insufficient_data=False,
        days=days,
        snapshot_count=len(snapshots),
        deltas=deltas,
        health_score=score,
    )
