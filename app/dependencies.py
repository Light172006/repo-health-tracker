from fastapi import Request

from app.github.client import GitHubClient


def get_github_client(request: Request) -> GitHubClient:
    client: GitHubClient = request.app.state.github_client
    return client
