from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from app.services.trend_service import calculate_health_score, calculate_trend


@dataclass
class FakeSnapshot:
    stars: int
    forks: int
    open_issues: int
    open_prs: int
    last_push_at: datetime | None


NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


def test_trend_zero_snapshots_returns_insufficient_data() -> None:
    result = calculate_trend([], days=30, now=NOW)
    assert result.insufficient_data is True
    assert result.snapshot_count == 0
    assert result.deltas is None
    assert result.health_score.activity_only is True
    assert result.health_score.total == 0
    assert result.health_score.activity.points == 0
    assert result.health_score.issue_pressure is None
    assert result.health_score.star_momentum is None


def test_trend_one_snapshot_returns_activity_only_score() -> None:
    snap = FakeSnapshot(
        stars=50,
        forks=5,
        open_issues=3,
        open_prs=1,
        last_push_at=NOW - timedelta(days=3),
    )
    result = calculate_trend([snap], days=30, now=NOW)
    assert result.insufficient_data is True
    assert result.snapshot_count == 1
    assert result.deltas is None
    assert result.health_score.activity_only is True
    assert result.health_score.activity.points == 40
    assert result.health_score.total == 40
    assert result.health_score.issue_pressure is None
    assert result.health_score.star_momentum is None


@pytest.mark.parametrize(
    ("days_ago", "expected_points"),
    [
        (None, 0),
        (0.0, 40),
        (7.0, 40),
        (7.1, 30),
        (30.0, 30),
        (31.0, 15),
        (90.0, 15),
        (91.0, 5),
        (365.0, 5),
        (366.0, 0),
    ],
)
def test_activity_score_thresholds(days_ago: float | None, expected_points: int) -> None:
    last_push = NOW - timedelta(days=days_ago) if days_ago is not None else None
    score = calculate_health_score(last_push, deltas=None, now=NOW)
    assert score.activity.points == expected_points
    assert score.total == expected_points


@pytest.mark.parametrize(
    ("start_issues", "end_issues", "expected_points", "expected_pct"),
    [
        (0, 0, 30, 0.0),
        (10, 8, 30, -20.0),
        (10, 10, 30, 0.0),
        (10, 11, 20, 10.0),
        (100, 125, 10, 25.0),
        (100, 126, 0, 26.0),
        (0, 4, 0, None),
    ],
)
def test_issue_pressure_thresholds_and_zero_baseline(
    start_issues: int,
    end_issues: int,
    expected_points: int,
    expected_pct: float | None,
) -> None:
    first = FakeSnapshot(stars=10, forks=2, open_issues=start_issues, open_prs=0, last_push_at=NOW)
    last = FakeSnapshot(stars=10, forks=2, open_issues=end_issues, open_prs=0, last_push_at=NOW)

    result = calculate_trend([first, last], days=30, now=NOW)
    assert result.deltas is not None
    assert result.deltas.open_issues.percent == expected_pct
    assert result.health_score.issue_pressure is not None
    assert result.health_score.issue_pressure.points == expected_points


@pytest.mark.parametrize(
    ("start_stars", "end_stars", "expected_points"),
    [
        (100, 105, 30),
        (100, 100, 15),
        (100, 95, 0),
    ],
)
def test_star_momentum_thresholds(
    start_stars: int, end_stars: int, expected_points: int
) -> None:
    first = FakeSnapshot(stars=start_stars, forks=1, open_issues=5, open_prs=1, last_push_at=NOW)
    last = FakeSnapshot(stars=end_stars, forks=1, open_issues=5, open_prs=1, last_push_at=NOW)

    result = calculate_trend([first, last], days=30, now=NOW)
    assert result.health_score.star_momentum is not None
    assert result.health_score.star_momentum.points == expected_points


def test_full_trend_compares_first_and_last_snapshots() -> None:
    s1 = FakeSnapshot(
        stars=100,
        forks=20,
        open_issues=10,
        open_prs=4,
        last_push_at=NOW - timedelta(days=20),
    )
    s2 = FakeSnapshot(
        stars=999,
        forks=999,
        open_issues=999,
        open_prs=999,
        last_push_at=NOW - timedelta(days=10),
    )
    s3 = FakeSnapshot(
        stars=120,
        forks=25,
        open_issues=8,
        open_prs=2,
        last_push_at=NOW - timedelta(days=2),
    )

    result = calculate_trend([s1, s2, s3], days=30, now=NOW)
    assert result.insufficient_data is False
    assert result.snapshot_count == 3
    assert result.deltas is not None
    assert result.deltas.stars.absolute == 20
    assert result.deltas.stars.percent == 20.0
    assert result.deltas.forks.absolute == 5
    assert result.deltas.open_issues.absolute == -2
    assert result.deltas.open_prs.absolute == -2
    assert result.deltas.open_prs.percent == -50.0

    # Activity (2d -> 40) + Issue pressure (-20% -> 30) + Star momentum (+20 -> 30) = 100
    assert result.health_score.activity_only is False
    assert result.health_score.total == 100
