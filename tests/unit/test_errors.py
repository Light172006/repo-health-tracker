from app.errors import (
    DatabaseUnavailable,
    ErrorDetail,
    ErrorResponse,
    RepoAlreadyTracked,
    RepoNotFound,
    RepoNotOnGitHub,
)


def test_error_response_serialization() -> None:
    resp = ErrorResponse(
        error=ErrorDetail(
            code="repo_not_found",
            message="Repository octocat/nope does not exist on GitHub.",
            details=None,
        )
    )
    assert resp.model_dump() == {
        "error": {
            "code": "repo_not_found",
            "message": "Repository octocat/nope does not exist on GitHub.",
            "details": None,
        }
    }


def test_domain_exceptions_status_and_codes() -> None:
    err_not_found = RepoNotFound("Repo 1 not found.")
    assert err_not_found.status_code == 404
    assert err_not_found.code == "repo_not_found"
    assert err_not_found.message == "Repo 1 not found."

    err_gh_not_found = RepoNotOnGitHub("Repo octocat/nope not on GitHub.")
    assert err_gh_not_found.status_code == 404
    assert err_gh_not_found.code == "github_repo_not_found"

    err_dup = RepoAlreadyTracked("Repo already tracked.", details={"id": 42})
    assert err_dup.status_code == 409
    assert err_dup.code == "repo_already_tracked"
    assert err_dup.details == {"id": 42}

    err_db = DatabaseUnavailable("Database unreachable.")
    assert err_db.status_code == 503
    assert err_db.code == "database_unavailable"
