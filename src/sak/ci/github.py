"""GitHub REST implementation: PR head commit and commit check-runs."""

from __future__ import annotations

from typing import Any, Sequence

from ..http import HttpClient, HttpError
from .base import CIError, PrIdentity, classify_scope

DEFAULT_API_BASE = "https://api.github.com"
API_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}
MAX_CHECKS = 300


class GitHubProvider:
    def __init__(
        self,
        http: HttpClient,
        api_base: str = DEFAULT_API_BASE,
        token: str | None = None,
        patterns: Sequence[str] = ("*sonar*",),
    ) -> None:
        self._http = http
        self._base = api_base.rstrip("/")
        self._token = token
        self._patterns = list(patterns) or ["*sonar*"]

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            return self._http.get_json(
                self._base + path,
                params=params,
                token=self._token,
                headers=API_HEADERS,
            )
        except HttpError as exc:
            raise CIError(f"github request failed: {exc}") from None

    def pr_identity(self, repo: str, pr: int) -> PrIdentity:
        data = self._get(f"/repos/{repo}/pulls/{int(pr)}")
        if not isinstance(data, dict):
            raise CIError(f"unexpected GitHub payload for {repo}#{pr}")
        head = data.get("head") or {}
        return PrIdentity(
            repo=repo,
            number=int(pr),
            head_sha=head.get("sha") or "",
            head_ref=head.get("ref") or "",
            url=data.get("html_url") or "",
            title=data.get("title") or "",
        )

    def check_runs(self, repo: str, sha: str, limit: int = MAX_CHECKS) -> list[dict[str, Any]]:
        checks: list[dict[str, Any]] = []
        page = 1
        while len(checks) < limit:
            data = self._get(
                f"/repos/{repo}/commits/{sha}/check-runs",
                {"per_page": 100, "page": page},
            )
            if not isinstance(data, dict):
                break
            batch = data.get("check_runs") or []
            for run in batch:
                name = run.get("name") or ""
                checks.append(
                    {
                        "name": name,
                        "status": run.get("status") or "",
                        "conclusion": run.get("conclusion") or "",
                        "scope": classify_scope(name, self._patterns),
                        "url": run.get("html_url") or "",
                    }
                )
            total = int(data.get("total_count") or 0)
            if not batch or len(checks) >= total:
                break
            page += 1
        return checks[:limit]
