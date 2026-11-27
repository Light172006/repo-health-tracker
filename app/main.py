import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.db import get_engine
from app.errors import AppError, ErrorDetail, ErrorResponse
from app.github.client import (
    GitHubBadResponse,
    GitHubClient,
    GitHubRateLimited,
    GitHubUnavailable,
    build_github_headers,
)
from app.logging_config import setup_logging
from app.routers import health, repos, sync

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    setup_logging(settings.log_level)
    engine = get_engine()
    http_client = httpx.AsyncClient(
        base_url=GitHubClient.BASE_URL,
        headers=build_github_headers(settings.github_token),
        timeout=settings.github_timeout_seconds,
        follow_redirects=True,
    )
    app.state.github_client = GitHubClient(http_client)
    logger.info("Application started")
    try:
        yield
    finally:
        await http_client.aclose()
        await engine.dispose()
        logger.info("Application stopped")


def _error_response(
    status_code: int,
    code: str,
    message: str,
    details: object = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(error=ErrorDetail(code=code, message=message, details=details))
    return JSONResponse(status_code=status_code, content=body.model_dump(), headers=headers)


def create_app() -> FastAPI:
    app = FastAPI(
        title="Repo Health Tracker",
        version="0.1.0",
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def log_requests(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "method=%s path=%s status=%d duration_ms=%.2f",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        logger.warning("Handled error code=%s message=%s", exc.code, exc.message)
        return _error_response(exc.status_code, exc.code, exc.message, exc.details)

    @app.exception_handler(GitHubRateLimited)
    async def handle_github_rate_limited(
        _request: Request, exc: GitHubRateLimited
    ) -> JSONResponse:
        logger.warning("GitHub rate limited: %s", exc)
        retry_after = str(exc.retry_after if exc.retry_after is not None else 60)
        return _error_response(
            503,
            "github_rate_limited",
            str(exc),
            headers={"Retry-After": retry_after},
        )

    @app.exception_handler(GitHubUnavailable)
    async def handle_github_unavailable(
        _request: Request, exc: GitHubUnavailable
    ) -> JSONResponse:
        logger.error("GitHub unavailable: %s", exc)
        return _error_response(502, "github_unavailable", str(exc))

    @app.exception_handler(GitHubBadResponse)
    async def handle_github_bad_response(
        _request: Request, exc: GitHubBadResponse
    ) -> JSONResponse:
        logger.error("GitHub bad response: %s", exc)
        return _error_response(502, "github_bad_response", str(exc))

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        logger.warning("Validation error: %s", exc.errors())
        return _error_response(
            422,
            "validation_error",
            "Request validation failed.",
            jsonable_encoder(exc.errors()),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, _exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error during request")
        return _error_response(500, "internal_error", "An unexpected internal error occurred.")

    app.include_router(health.router)
    app.include_router(repos.router)
    app.include_router(sync.router)
    return app


app = create_app()
