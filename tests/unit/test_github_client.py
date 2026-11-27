import time

import httpx
import pytest
import respx

from app.github.client import (
    GitHubBadResponse,
    GitHubClient,
    GitHubNotFound,
    GitHubRateLimited,
    GitHubUnavailable,
    build_github_headers,
)


def _sample_repo_payload(
    *,
    repo_id: int = 1296269,
    owner: str = "Octocat",
    name: str = "Hello-World",
    stars: int = 2500,
    forks: int = 1200,
    open_issues_count: int = 15,
    pushed_at: str | None = "2026-11-20T10:00:00Z",
) -> dict[str, object]:
    return {
        "id": repo_id,
        "owner": {"login": owner},
        "name": name,
        "stargazers_count": stars,
        "forks_count": forks,
        "open_issues_count": open_issues_count,
        "pushed_at": pushed_at,
    }


def _make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=GitHubClient.BASE_URL, follow_redirects=True)


def test_build_github_headers() -> None:
    no_token = build_github_headers(None)
    assert no_token["Accept"] == "application/vnd.github+json"
    assert "User-Agent" in no_token
    assert "Authorization" not in no_token

    with_token = build_github_headers("ghp_abc")
    assert with_token["Authorization"] == "Bearer ghp_abc"


@respx.mock
async def test_fetch_stats_subtracts_prs_from_link_header() -> None:
    respx.get("https://api.github.com/repos/octocat/hello-world").mock(
        return_value=httpx.Response(200, json=_sample_repo_payload(open_issues_count=50))
    )
    respx.get(
        "https://api.github.com/repos/Octocat/Hello-World/pulls",
        params={"state": "open", "per_page": "1"},
    ).mock(
        return_value=httpx.Response(
            200,
            json=[{"id": 1}],
            headers={
                "Link": (
                    '<https://api.github.com/repos/Octocat/Hello-World/pulls?state=open&per_page=1&page=2>; rel="next", '
                    '<https://api.github.com/repos/Octocat/Hello-World/pulls?state=open&per_page=1&page=12>; rel="last"'
                )
            },
        )
    )

    async with _make_client() as http_client:
        gh = GitHubClient(http_client, retry_backoff_seconds=0)
        stats = await gh.fetch_stats("octocat", "hello-world")

    assert stats.github_id == 1296269
    assert stats.owner == "Octocat"
    assert stats.name == "Hello-World"
    assert stats.open_prs == 12
    assert stats.open_issues == 38


@respx.mock
@pytest.mark.parametrize(("body", "expected_prs"), [([], 0), ([{"id": 1}], 1)])
async def test_fetch_open_prs_without_link_header(
    body: list[dict[str, int]], expected_prs: int
) -> None:
    respx.get("https://api.github.com/repos/octocat/repo/pulls").mock(
        return_value=httpx.Response(200, json=body)
    )

    async with _make_client() as http_client:
        gh = GitHubClient(http_client, retry_backoff_seconds=0)
        assert await gh.fetch_open_prs("octocat", "repo") == expected_prs


@respx.mock
async def test_fetch_repo_follows_301_redirect() -> None:
    respx.get("https://api.github.com/repos/old/name").mock(
        return_value=httpx.Response(
            301, headers={"Location": "https://api.github.com/repos/NewOrg/NewName"}
        )
    )
    respx.get("https://api.github.com/repos/NewOrg/NewName").mock(
        return_value=httpx.Response(
            200, json=_sample_repo_payload(owner="NewOrg", name="NewName")
        )
    )

    async with _make_client() as http_client:
        gh = GitHubClient(http_client, retry_backoff_seconds=0)
        repo = await gh.fetch_repo("old", "name")

    assert repo.owner.login == "NewOrg"
    assert repo.name == "NewName"


@respx.mock
async def test_fetch_repo_404_raises_not_found_without_retry() -> None:
    route = respx.get("https://api.github.com/repos/octocat/missing").mock(
        return_value=httpx.Response(404)
    )

    async with _make_client() as http_client:
        gh = GitHubClient(http_client, retry_backoff_seconds=0)
        with pytest.raises(GitHubNotFound):
            await gh.fetch_repo("octocat", "missing")

    assert route.call_count == 1


@respx.mock
async def test_fetch_repo_rate_limit_429_and_403() -> None:
    respx.get("https://api.github.com/repos/a/b").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "45"})
    )
    reset_ts = str(int(time.time()) + 120)
    respx.get("https://api.github.com/repos/c/d").mock(
        return_value=httpx.Response(
            403,
            headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": reset_ts},
        )
    )

    async with _make_client() as http_client:
        gh = GitHubClient(http_client, retry_backoff_seconds=0)
        with pytest.raises(GitHubRateLimited) as exc_429:
            await gh.fetch_repo("a", "b")
        assert exc_429.value.retry_after == 45

        with pytest.raises(GitHubRateLimited) as exc_403:
            await gh.fetch_repo("c", "d")
        assert exc_403.value.retry_after is not None and exc_403.value.retry_after > 0


@respx.mock
async def test_fetch_repo_retries_once_on_5xx_and_timeout() -> None:
    route_5xx = respx.get("https://api.github.com/repos/octocat/flaky").mock(
        side_effect=[
            httpx.Response(502),
            httpx.Response(200, json=_sample_repo_payload()),
        ]
    )
    route_timeout = respx.get("https://api.github.com/repos/octocat/slow").mock(
        side_effect=[
            httpx.ReadTimeout("timed out"),
            httpx.Response(200, json=_sample_repo_payload()),
        ]
    )
    route_down = respx.get("https://api.github.com/repos/octocat/down").mock(
        side_effect=[httpx.Response(503), httpx.Response(503)]
    )

    async with _make_client() as http_client:
        gh = GitHubClient(http_client, retry_backoff_seconds=0)
        assert (await gh.fetch_repo("octocat", "flaky")).id == 1296269
        assert (await gh.fetch_repo("octocat", "slow")).id == 1296269
        with pytest.raises(GitHubUnavailable):
            await gh.fetch_repo("octocat", "down")

    assert route_5xx.call_count == 2
    assert route_timeout.call_count == 2
    assert route_down.call_count == 2


@respx.mock
@pytest.mark.parametrize(
    "bad_payload",
    [
        b"not json",
        b'{"id": true, "owner": {"login": "a"}, "name": "b", "stargazers_count": 0, "forks_count": 0, "open_issues_count": 0}',
        b'{"id": 1, "name": "b"}',
    ],
)
async def test_fetch_repo_bad_shape_raises_bad_response(bad_payload: bytes) -> None:
    respx.get("https://api.github.com/repos/octocat/bad").mock(
        return_value=httpx.Response(200, content=bad_payload)
    )

    async with _make_client() as http_client:
        gh = GitHubClient(http_client, retry_backoff_seconds=0)
        with pytest.raises(GitHubBadResponse):
            await gh.fetch_repo("octocat", "bad")
