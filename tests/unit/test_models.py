from app.models import Base, Repo, Snapshot, SyncRun


def test_models_metadata_tables_and_indexes() -> None:
    tables = Base.metadata.tables
    assert set(tables.keys()) == {"repos", "snapshots", "sync_runs"}

    repos_table = tables["repos"]
    assert Repo.__tablename__ == "repos"
    assert {"id", "github_id", "owner", "name", "created_at", "last_synced_at"}.issubset(
        repos_table.columns.keys()
    )
    repo_index_names = {idx.name for idx in repos_table.indexes}
    assert "uq_repos_owner_name_lower" in repo_index_names

    snapshots_table = tables["snapshots"]
    assert Snapshot.__tablename__ == "snapshots"
    assert {
        "id",
        "repo_id",
        "taken_at",
        "stars",
        "forks",
        "open_issues",
        "open_prs",
        "last_push_at",
    }.issubset(snapshots_table.columns.keys())
    snapshot_index_names = {idx.name for idx in snapshots_table.indexes}
    assert "ix_snapshots_repo_taken" in snapshot_index_names

    sync_runs_table = tables["sync_runs"]
    assert SyncRun.__tablename__ == "sync_runs"
    assert {"id", "started_at", "finished_at", "repos_ok", "repos_failed"}.issubset(
        sync_runs_table.columns.keys()
    )
