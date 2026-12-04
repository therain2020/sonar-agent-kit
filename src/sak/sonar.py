"""SonarQube Web API client with best-effort capability probing.

Community Edition cannot analyze pull requests or named branches, so callers
must be ready to fall back to project-wide queries. This module reports the
upstream HTTP status unchanged (via :class:`SonarError`, an ``HttpError``
subclass) so the digest layer can decide when a fallback is warranted.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Sequence

from .http import HttpClient, HttpError, hostname

DEFAULT_METRICS: tuple[str, ...] = (
    "coverage",
    "new_coverage",
    "bugs",
    "new_bugs",
    "vulnerabilities",
    "new_vulnerabilities",
    "code_smells",
    "new_code_smells",
    "ncloc",
)

PR_UNSUPPORTED_STATUSES = (400, 404)
MAX_PAGES = 20


class SonarError(HttpError):
    pass


@dataclass(frozen=True)
class Capabilities:
    version: str = ""
    edition: str | None = None
    cloud: bool = False
    pr_analysis: bool | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "edition": self.edition,
            "cloud": self.cloud,
            "pr_analysis": self.pr_analysis,
        }


class SonarClient:
    def __init__(self, http: HttpClient, host: str, token: str | None = None) -> None:
        self._http = http
        self._host = host.rstrip("/")
        self._token = token
        self._capabilities: Capabilities | None = None

    @property
    def host(self) -> str:
        return self._host

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            return self._http.get_json(self._host + path, params=params, token=self._token)
        except HttpError as exc:
            raise SonarError(exc.status, exc.url, exc.detail) from None

    def capabilities(self, refresh: bool = False) -> Capabilities:
        if self._capabilities is not None and not refresh:
            return self._capabilities
        cloud = hostname(self._host).endswith("sonarcloud.io")
        version = ""
        edition: str | None = None
        try:
            version = self._http.get_text(
                self._host + "/api/server/version", token=self._token
            ).strip()
        except HttpError:
            pass
        try:
            status = self._get_json("/api/system/status")
            raw = status.get("edition") if isinstance(status, dict) else None
            edition = raw.lower() if isinstance(raw, str) and raw else None
        except HttpError:
            pass
        pr_analysis: bool | None = None
        if cloud:
            pr_analysis = True
        elif edition is not None:
            pr_analysis = edition not in ("community", "community edition")
        self._capabilities = Capabilities(
            version=version, edition=edition, cloud=cloud, pr_analysis=pr_analysis
        )
        return self._capabilities

    def quality_gate(
        self,
        project_key: str,
        pull_request: int | str | None = None,
        branch: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"projectKey": project_key}
        if pull_request is not None:
            params["pullRequest"] = str(pull_request)
        elif branch:
            params["branch"] = branch
        data = self._get_json("/api/qualitygates/project_status", params)
        status = (data.get("projectStatus") or {}) if isinstance(data, dict) else {}
        conditions = []
        for condition in status.get("conditions") or []:
            conditions.append(
                {
                    "metric": condition.get("metricKey"),
                    "status": condition.get("status"),
                    "actual": condition.get("actualValue"),
                    "threshold": condition.get("errorThreshold"),
                    "comparator": condition.get("comparator"),
                }
            )
        return {"status": status.get("status") or "NONE", "conditions": conditions}

    def issues(
        self,
        project_key: str,
        types: Sequence[str] | None = None,
        severities: Sequence[str] | None = None,
        pull_request: int | str | None = None,
        branch: str | None = None,
        new_code: bool = False,
        since_leak: bool = False,
        limit: int = 100,
        page_size: int = 100,
    ) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        total = 0
        page = 1
        while len(items) < limit and page <= MAX_PAGES:
            params: dict[str, Any] = {
                "componentKeys": project_key,
                "resolved": "false",
                "ps": page_size,
                "p": page,
            }
            if types:
                params["types"] = ",".join(types)
            if severities:
                params["severities"] = ",".join(severities)
            if pull_request is not None:
                params["pullRequest"] = str(pull_request)
            elif branch:
                params["branch"] = branch
            if new_code:
                params["inNewCodePeriod"] = "true"
            if since_leak:
                params["sinceLeakPeriod"] = "true"
            data = self._get_json("/api/issues/search", params)
            batch = (data.get("issues") or []) if isinstance(data, dict) else []
            total = int(data.get("total") or 0) if isinstance(data, dict) else 0
            for issue in batch:
                items.append(_compact_issue(issue))
                if len(items) >= limit:
                    break
            if not batch or len(items) >= total:
                break
            page += 1
        return {"total": total, "items": items}

    def issue_stats(
        self,
        project_key: str,
        pull_request: int | str | None = None,
        branch: str | None = None,
    ) -> dict[str, Any]:
        """Exact counts by type and severity, independent of the fetch limit."""
        params: dict[str, Any] = {
            "componentKeys": project_key,
            "resolved": "false",
            "facets": "types,severities",
            "ps": 1,
            "p": 1,
        }
        if pull_request is not None:
            params["pullRequest"] = str(pull_request)
        elif branch:
            params["branch"] = branch
        data = self._get_json("/api/issues/search", params)
        facets: dict[str, dict[str, int]] = {"types": {}, "severities": {}}
        if isinstance(data, dict):
            for facet in data.get("facets") or []:
                property_name = facet.get("property")
                if property_name in facets:
                    facets[property_name] = {
                        str(value.get("val")): int(value.get("count") or 0)
                        for value in facet.get("values") or []
                    }
        return {
            "total": int(data.get("total") or 0) if isinstance(data, dict) else 0,
            "by_type": facets["types"],
            "by_severity": facets["severities"],
        }

    def measures(
        self,
        project_key: str,
        metric_keys: Iterable[str] = DEFAULT_METRICS,
        pull_request: int | str | None = None,
        branch: str | None = None,
    ) -> dict[str, str | None]:
        params: dict[str, Any] = {
            "component": project_key,
            "metricKeys": ",".join(metric_keys),
        }
        if pull_request is not None:
            params["pullRequest"] = str(pull_request)
        elif branch:
            params["branch"] = branch
        data = self._get_json("/api/measures/component", params)
        component = (data.get("component") or {}) if isinstance(data, dict) else {}
        return {
            measure.get("metric"): measure.get("value")
            for measure in component.get("measures") or []
        }


def _compact_issue(issue: dict[str, Any]) -> dict[str, Any]:
    component = issue.get("component") or ""
    return {
        "key": issue.get("key"),
        "rule": issue.get("rule"),
        "severity": issue.get("severity"),
        "type": issue.get("type"),
        "component": component.split(":", 1)[-1],
        "line": issue.get("line"),
        "message": issue.get("message"),
    }
