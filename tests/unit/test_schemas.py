from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.schemas import RepoCreate, RepoDetailResponse, RepoResponse, SnapshotResponse


def test_repo_create_valid_inputs() -> None:
    repo = RepoCreate(owner="octocat", name="Hello-World")
    assert repo.owner == "octocat"
    assert repo.name == "Hello-World"

    assert RepoCreate(owner="a", name="next.js").name == "next.js"
    assert RepoCreate(owner="org-1", name="my_repo.v2").owner == "org-1"


@pytest.mark.parametrize(
    ("owner", "name"),
    [
        ("", "repo"),
        ("octocat", ""),
        ("-octocat", "repo"),
        ("octocat-", "repo"),
        ("octo/cat", "repo"),
        ("octo cat", "repo"),
        ("a" * 40, "repo"),
        ("octocat", "."),
        ("octocat", ".."),
        ("octocat", "bad/name"),
        ("octocat", "bad name"),
        ("octocat", "a" * 101),
    ],
)
def test_repo_create_invalid_inputs_raise_validation_error(owner: str, name: str) -> None:
    with pytest.raises(ValidationError):
        RepoCreate(owner=owner, name=name)


def test_repo_detail_response_with_and_without_snapshot() -> None:
    now = datetime.now(UTC)
    repo = RepoResponse(
        id=1,
        github_id=12345,
        owner="octocat",
        name="Hello-World",
        created_at=now,
        last_synced_at=None,
    )
    assert repo.last_synced_at is None

    detail_none = RepoDetailResponse(**repo.model_dump(), latest_snapshot=None)
    assert detail_none.latest_snapshot is None

    snap = SnapshotResponse(
        id=10,
        repo_id=1,
        taken_at=now,
        stars=100,
        forks=20,
        open_issues=5,
        open_prs=2,
        last_push_at=now,
    )
    detail_with_snap = RepoDetailResponse(**repo.model_dump(), latest_snapshot=snap)
    assert detail_with_snap.latest_snapshot is not None
    assert detail_with_snap.latest_snapshot.stars == 100


def test_response_schemas_enforce_field_constraints() -> None:
    now = datetime.now(UTC)
    with pytest.raises(ValidationError):
        SnapshotResponse(
            id=1,
            repo_id=1,
            taken_at=now,
            stars=-1,
            forks=0,
            open_issues=0,
            open_prs=0,
            last_push_at=None,
        )

    with pytest.raises(ValidationError):
        RepoResponse(
            id=0,
            github_id=12345,
            owner="octocat",
            name="Hello-World",
            created_at=now,
            last_synced_at=None,
        )
