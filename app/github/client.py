import asyncio
import logging
import re
import time
from datetime import datetime
from typing import Annotated, Any
from urllib.parse import parse_qs, urlparse

import httpx
from pydantic import BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)

_LINK_LAST_RE = re.compile(r'<([^>]+)>;\s*rel="last"')
_StrictNonNegInt = Annotated[int, Field(strict=True, ge=0)]
_StrictNonEmptyStr = Annotated[str, Field(strict=True, min_length=1)]


class GitHubError(Exception):
    pass


class GitHubNotFound(GitHubError):
    pass


class GitHubRateLimited(GitHubError):
    def __init__(self, message: str, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class GitHubUnavailable(GitHubError):
    pass


class GitHubBadResponse(GitHubError):
    pass


class GitHubOwner(BaseModel):
    login: _StrictNonEmptyStr


class GitHubRepo(BaseModel):
    id: Annotated[int, Field(strict=True, gt=0)]
    owner: GitHubOwner
    name: _StrictNonEmptyStr
    stargazers_count: _StrictNonNegInt
    forks_count: _StrictNonNegInt
    open_issues_count: _StrictNonNegInt
    pushed_at: datetime | None = None


class GitHubRepoStats(BaseModel):
    github_id: int
    owner: str
    name: str
    stars: int
    forks: int
    open_issues: int
    open_prs: int
    last_push_at: datetime | None


def build_github_headers(token: str | None) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "repo-health-tracker",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


class GitHubClient:
    BASE_URL = "https://api.github.com"

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        retry_backoff_seconds: float = 0.5,
    ) -> None:
        self._client = http_client
        self._retry_backoff_seconds = retry_backoff_seconds

    async def fetch_repo(self, owner: str, name: str) -> GitHubRepo:
        response = await self._request(f"/repos/{owner}/{name}")
        try:
            return GitHubRepo.model_validate_json(response.content)
        except ValidationError as exc:
            raise GitHubBadResponse("GitHub repository payload has invalid shape.") from exc

    async def fetch_open_prs(self, owner: str, name: str) -> int:
        response = await self._request(
            f"/repos/{owner}/{name}/pulls",
            params={"state": "open", "per_page": 1},
        )
        return self._parse_open_prs(response)

    async def fetch_stats(self, owner: str, name: str) -> GitHubRepoStats:
        repo = await self.fetch_repo(owner, name)
        # Use canonical owner/name from GitHub in case the repository was redirected/renamed.
        open_prs = await self.fetch_open_prs(repo.owner.login, repo.name)
        # GitHub's open_issues_count includes pull requests; subtract open PRs once here.
        open_issues = max(0, repo.open_issues_count - open_prs)
        return GitHubRepoStats(
            github_id=repo.id,
            owner=repo.owner.login,
            name=repo.name,
            stars=repo.stargazers_count,
            forks=repo.forks_count,
            open_issues=open_issues,
            open_prs=open_prs,
            last_push_at=repo.pushed_at,
        )

    async def _request(
        self,
        endpoint: str,
        params: dict[str, str | int] | None = None,
    ) -> httpx.Response:
        for attempt in range(2):
            start = time.perf_counter()
            try:
                response = await self._client.get(endpoint, params=params)
            except (httpx.TimeoutException, httpx.RequestError) as exc:
                duration_ms = (time.perf_counter() - start) * 1000
                logger.warning(
                    "github_call endpoint=%s error=%s attempt=%d duration_ms=%.2f",
                    endpoint,
                    type(exc).__name__,
                    attempt + 1,
                    duration_ms,
                )
                if attempt == 0:
                    await asyncio.sleep(self._retry_backoff_seconds)
                    continue
                raise GitHubUnavailable(
                    f"GitHub request to {endpoint} failed after retry."
                ) from exc

            duration_ms = (time.perf_counter() - start) * 1000
            remaining = response.headers.get("X-RateLimit-Remaining", "-")
            logger.info(
                "github_call endpoint=%s status=%d duration_ms=%.2f rate_limit_remaining=%s",
                endpoint,
                response.status_code,
                duration_ms,
                remaining,
            )

            if response.status_code == 404:
                raise GitHubNotFound(f"GitHub resource not found: {endpoint}")

            if response.status_code == 429 or (
                response.status_code == 403 and remaining == "0"
            ):
                retry_after = self._extract_retry_after(response.headers)
                raise GitHubRateLimited(
                    "GitHub API rate limit exceeded.",
                    retry_after=retry_after,
                )

            if response.status_code >= 500:
                if attempt == 0:
                    await asyncio.sleep(self._retry_backoff_seconds)
                    continue
                raise GitHubUnavailable(
                    f"GitHub returned server error {response.status_code} for {endpoint}."
                )

            if response.status_code >= 400:
                raise GitHubUnavailable(
                    f"GitHub returned unexpected status {response.status_code} for {endpoint}."
                )

            return response

        raise GitHubUnavailable(f"GitHub request to {endpoint} failed.")

    @staticmethod
    def _extract_retry_after(headers: httpx.Headers) -> int | None:
        retry_after_raw = headers.get("Retry-After")
        if retry_after_raw is not None and retry_after_raw.isdigit():
            return max(1, int(retry_after_raw))

        reset_raw = headers.get("X-RateLimit-Reset")
        if reset_raw is not None and reset_raw.isdigit():
            return max(1, int(reset_raw) - int(time.time()))

        return None

    @staticmethod
    def _parse_open_prs(response: httpx.Response) -> int:
        link_header = response.headers.get("Link")
        if link_header:
            match = _LINK_LAST_RE.search(link_header)
            if match is None:
                raise GitHubBadResponse("GitHub pulls Link header missing 'last' relation.")
            page_values = parse_qs(urlparse(match.group(1)).query).get("page")
            if not page_values or not page_values[0].isdigit():
                raise GitHubBadResponse("GitHub pulls Link header missing valid 'page' param.")
            return int(page_values[0])

        try:
            data: Any = response.json()
        except ValueError as exc:
            raise GitHubBadResponse("GitHub returned invalid JSON for pulls.") from exc

        if not isinstance(data, list):
            raise GitHubBadResponse("GitHub pulls payload must be a JSON array.")

        return len(data)
