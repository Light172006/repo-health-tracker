from typing import Any

from pydantic import BaseModel


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: Any | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class AppError(Exception):
    status_code: int = 500
    code: str = "internal_error"

    def __init__(self, message: str, details: Any | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class RepoNotFound(AppError):
    status_code = 404
    code = "repo_not_found"


class RepoNotOnGitHub(AppError):
    status_code = 404
    code = "github_repo_not_found"


class RepoAlreadyTracked(AppError):
    status_code = 409
    code = "repo_already_tracked"


class DatabaseUnavailable(AppError):
    status_code = 503
    code = "database_unavailable"
