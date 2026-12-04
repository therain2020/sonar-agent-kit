"""Joint CI + Sonar digest: schema, degradation, verdict, and exit codes.

Exit codes: ``0`` pass, ``1`` fail (Sonar check failure or quality gate ERROR),
``2`` unknown (tool, network, config error, or missing analysis).
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

from . import credentials, local
from .ci.base import aggregate_checks
from .ci.github import GitHubProvider
from .config import load_config
from .http import HttpClient, HttpError, hostname
from .sonar import DEFAULT_METRICS, SonarClient

REPORT_SCHEMA = "sak.report/1"
PROJECT_SCHEMA = "sak.project/1"
ISSUES_SCHEMA = "sak.issues/1"


class DigestError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_sonar(cfg: dict[str, Any], ca_bundle: str | None = None) -> SonarClient:
    sonar_cfg = cfg.get("sonar") or {}
    host = (sonar_cfg.get("host") or "").strip()
    if not host:
        raise DigestError("sonar host is not configured; run: sak init")
    token, _ = credentials.get_token("sonar")
    if not token:
        raise DigestError("sonar token is missing; run: sak auth set sonar")
    http = HttpClient(
        {hostname(host)}, ca_bundle=sonar_cfg.get("ca_bundle") or ca_bundle
    )
    return SonarClient(http, host, token)


def make_github(cfg: dict[str, Any]) -> GitHubProvider:
    ci_cfg = cfg.get("ci") or {}
    host = (ci_cfg.get("host") or "https://api.github.com").strip()
    token, _ = credentials.resolve_github_token(ci_cfg.get("auth") or "auto")
    if not token:
        raise DigestError(
            "github authentication is unavailable; run: sak auth set github "
            "or install and log in with gh"
        )
    http = HttpClient({hostname(host)})
    return GitHubProvider(
        http,
        host,
        token,
        patterns=ci_cfg.get("sonar_check_patterns") or ["*sonar*"],
    )


def decide_verdict(
    gate_status: str | None, sonar_check_state: str, sonar_error: str | None
) -> tuple[str, int]:
    """Map Sonar signals to ``(verdict, exit_code)``; the gate is authoritative."""
    if sonar_error is not None or gate_status is None:
        return "unknown", 2
    if sonar_check_state == "failure" or gate_status == "ERROR":
        return "fail", 1
    if gate_status == "OK":
        return "pass", 0
    return "unknown", 2


def _count_by(issues: Sequence[dict[str, Any]], field: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for issue in issues:
        key = issue.get(field) or "UNKNOWN"
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


def local_repo_root(
    cfg: dict[str, Any], repo: str, override: str | None = None
) -> Any:
    explicit = override or ((cfg.get("ci") or {}).get("local_repos") or {}).get(repo)
    if explicit:
        if not Path(explicit).is_dir():
            raise DigestError(f"local repository path does not exist: {explicit}")
        root = local.find_repo_root(explicit)
        if root is None:
            raise DigestError(f"local repository not found at {explicit}")
        return root
    return local.find_repo_root()


def build_report(
    repo: str,
    pr_number: int,
    project_key: str | None = None,
    cfg: dict[str, Any] | None = None,
    issue_limit: int = 200,
    repo_path: str | None = None,
) -> tuple[dict[str, Any], int]:
    cfg = cfg or load_config()
    projects = (cfg.get("sonar") or {}).get("projects") or {}
    key = project_key or projects.get(repo)
    if not key:
        raise DigestError(
            f"no Sonar project mapped for {repo!r}; pass --project-key or run: sak init"
        )

    sonar = make_sonar(cfg)
    github = make_github(cfg)

    identity = github.pr_identity(repo, pr_number)
    if not identity.head_sha:
        raise DigestError(f"GitHub returned no head commit for {repo}#{pr_number}")
    checks = github.check_runs(repo, identity.head_sha)
    sonar_checks = [check for check in checks if check.get("scope") == "sonar"]
    sonar_state = aggregate_checks(sonar_checks)
    ci_state = aggregate_checks(checks)
    if ci_state == "none":
        ci_state = "unknown"

    root = local_repo_root(cfg, repo, repo_path)
    checkout = local.check_report_checkout(
        root, identity.head_sha, identity.head_ref or None
    )
    snippet_context = int((cfg.get("report") or {}).get("snippet_context") or 3)

    caps = sonar.capabilities()
    degraded_reasons: list[str] = []
    sonar_error: str | None = None
    gate: dict[str, Any] | None = None
    issues: dict[str, Any] | None = None

    if caps.pr_analysis is False:
        degraded_reasons.append(
            "Community Edition: PR analysis unavailable; using project-wide quality gate"
        )

    try:
        if caps.pr_analysis is not False:
            try:
                gate = sonar.quality_gate(key, pull_request=pr_number)
            except HttpError as exc:
                if exc.status in (400, 404):
                    degraded_reasons.append(
                        f"PR-scoped quality gate unavailable (HTTP {exc.status}); "
                        "using project-wide status"
                    )
                else:
                    raise
        if gate is None:
            gate = sonar.quality_gate(key)

        issue_calls: list[Callable[[], dict[str, Any]]] = []
        if caps.pr_analysis is not False:
            issue_calls.append(
                lambda: sonar.issues(
                    key, pull_request=pr_number, new_code=True, limit=issue_limit
                )
            )
        issue_calls.append(
            lambda: sonar.issues(key, since_leak=True, limit=issue_limit)
        )
        issue_calls.append(lambda: sonar.issues(key, limit=issue_limit))
        last_error: HttpError | None = None
        for index, call in enumerate(issue_calls):
            try:
                issues = call()
                if index > 0:
                    degraded_reasons.append(
                        "new-code issue filter unavailable; using unresolved issues"
                    )
                break
            except HttpError as exc:
                if exc.status in (400, 404):
                    last_error = exc
                    continue
                raise
        if issues is None and last_error is not None:
            raise last_error
    except HttpError as exc:
        sonar_error = str(exc)
        gate = None

    stats: dict[str, Any] | None = None
    if sonar_error is None:
        try:
            if caps.pr_analysis is not False:
                try:
                    stats = sonar.issue_stats(key, pull_request=pr_number)
                except HttpError:
                    stats = None
            if stats is None:
                stats = sonar.issue_stats(key)
        except HttpError:
            stats = None

    gate_status = (gate or {}).get("status")
    verdict, exit_code = decide_verdict(gate_status, sonar_state, sonar_error)
    items = (issues or {}).get("items") or []
    if checkout.status == "match":
        for item in items:
            window = local.snippet(
                root, item.get("component") or "", item.get("line"), snippet_context
            )
            if window:
                item["snippet"] = window

    report: dict[str, Any] = {
        "schema": REPORT_SCHEMA,
        "generated_at": _now(),
        "repo": repo,
        "pr": int(pr_number),
        "commit": identity.head_sha,
        "ci": {
            "state": ci_state,
            "sonar_check_state": sonar_state,
            "checks": checks,
        },
        "sonar": {
            "host": sonar.host,
            "project_key": key,
            "analysis_id": None,
            "capabilities": caps.as_dict(),
            "gate": gate,
            "new_code_issues": {
                "total": int((issues or {}).get("total") or 0),
                "by_type": _count_by(items, "type"),
                "items": items,
            },
            "stats": stats,
            "error": sonar_error,
        },
        "verdict": verdict,
        "local": checkout.as_dict(),
        "degraded": bool(degraded_reasons),
        "degraded_reason": "; ".join(degraded_reasons) or None,
    }
    return report, exit_code


def build_project(
    project_key: str,
    branch: str | None = None,
    cfg: dict[str, Any] | None = None,
    repo_path: str | None = None,
) -> dict[str, Any]:
    cfg = cfg or load_config()
    sonar = make_sonar(cfg)
    caps = sonar.capabilities()
    degraded_reason: str | None = None

    def fetch(use_branch: bool) -> tuple[
        dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any] | None
    ]:
        target = branch if use_branch else None
        stats: dict[str, Any] | None
        try:
            stats = sonar.issue_stats(project_key, branch=target)
        except HttpError:
            stats = None
        return (
            sonar.quality_gate(project_key, branch=target),
            sonar.measures(project_key, DEFAULT_METRICS, branch=target),
            sonar.issues(project_key, branch=target, limit=1000),
            stats,
        )

    try:
        gate, measures, issues, stats = fetch(True)
    except HttpError as exc:
        if branch and exc.status in (400, 404):
            gate, measures, issues, stats = fetch(False)
            degraded_reason = (
                f"branch analysis unavailable (HTTP {exc.status}); "
                "showing default branch"
            )
        else:
            raise

    items = issues.get("items") or []
    root = local.find_repo_root(repo_path) if repo_path else local.find_repo_root()
    checkout = local.check_branch_checkout(root, None if degraded_reason else branch)
    snippet_context = int((cfg.get("report") or {}).get("snippet_context") or 3)
    if checkout.status in ("match", "unverified"):
        for item in items:
            window = local.snippet(
                root, item.get("component") or "", item.get("line"), snippet_context
            )
            if window:
                item["snippet"] = window
    return {
        "schema": PROJECT_SCHEMA,
        "generated_at": _now(),
        "host": sonar.host,
        "project_key": project_key,
        "branch": None if degraded_reason else branch,
        "capabilities": caps.as_dict(),
        "gate": gate,
        "measures": measures,
        "unresolved_issues": int(issues.get("total") or 0),
        "by_type": _count_by(items, "type"),
        "items": items,
        "stats": stats,
        "local": checkout.as_dict(),
        "degraded": degraded_reason is not None,
        "degraded_reason": degraded_reason,
    }


def build_issues(
    project_key: str,
    types: Sequence[str] | None = None,
    severities: Sequence[str] | None = None,
    branch: str | None = None,
    limit: int = 100,
    cfg: dict[str, Any] | None = None,
    repo_path: str | None = None,
) -> dict[str, Any]:
    cfg = cfg or load_config()
    sonar = make_sonar(cfg)
    degraded_reason: str | None = None

    def fetch(use_branch: bool) -> dict[str, Any]:
        return sonar.issues(
            project_key,
            types=types,
            severities=severities,
            branch=branch if use_branch else None,
            limit=limit,
        )

    try:
        data = fetch(True)
    except HttpError as exc:
        if branch and exc.status in (400, 404):
            data = fetch(False)
            degraded_reason = (
                f"branch analysis unavailable (HTTP {exc.status}); "
                "showing default branch"
            )
        else:
            raise

    items = data.get("items") or []
    root = local.find_repo_root(repo_path) if repo_path else local.find_repo_root()
    checkout = local.check_branch_checkout(root, branch)
    snippet_context = int((cfg.get("report") or {}).get("snippet_context") or 3)
    if checkout.status in ("match", "unverified"):
        for item in items:
            window = local.snippet(
                root, item.get("component") or "", item.get("line"), snippet_context
            )
            if window:
                item["snippet"] = window

    return {
        "schema": ISSUES_SCHEMA,
        "generated_at": _now(),
        "project_key": project_key,
        "branch": None if degraded_reason else branch,
        "total": int(data.get("total") or 0),
        "by_type": _count_by(items, "type"),
        "by_severity": _count_by(items, "severity"),
        "items": items,
        "local": checkout.as_dict(),
        "degraded": degraded_reason is not None,
        "degraded_reason": degraded_reason,
    }


def _local_note(data: dict[str, Any]) -> str | None:
    info = data.get("local") or {}
    status = info.get("status")
    if status == "mismatch":
        return f"local checkout: MISMATCH - {info.get('hint')}"
    if status == "missing":
        return f"local checkout: NOT FOUND - {info.get('hint')}"
    if status == "unverified":
        return f"local checkout: unverified ({info.get('branch') or '-'}) - {info.get('hint')}"
    return None


def _snippet_lines(snippet: dict[str, Any] | None) -> list[str]:
    if not snippet:
        return []
    rendered = []
    for entry in snippet.get("lines") or []:
        marker = ">>>" if entry.get("line") == snippet.get("line") else "   "
        rendered.append(
            f"      {marker} {str(entry.get('line', '')):>4} | {entry.get('code', '')}"
        )
    return rendered


def render_report_text(report: dict[str, Any], exit_code: int, full: bool = False) -> str:
    ci = report["ci"]
    sonar = report["sonar"]
    gate = sonar.get("gate") or {}
    issues = sonar["new_code_issues"]
    lines = [
        f"repo: {report['repo']}  PR #{report['pr']}  commit {report['commit'][:7]}",
        f"ci: {ci['state']}  sonar check: {ci['sonar_check_state']}",
    ]
    note = _local_note(report)
    if note:
        lines.append(note)
    failing = [
        check["name"]
        for check in ci["checks"]
        if check["scope"] == "context" and check.get("conclusion") == "failure"
    ]
    if failing:
        lines.append(f"  failing context checks: {', '.join(failing)}")
    if sonar.get("error"):
        lines.append(f"sonar: ERROR {sonar['error']}")
    else:
        lines.append(f"sonar: {sonar['host']}  project {sonar['project_key']}")
        lines.append(f"gate: {gate.get('status')}")
        for condition in gate.get("conditions") or []:
            if condition.get("status") == "ERROR":
                lines.append(
                    f"  {condition['metric']}: ERROR "
                    f"(actual {condition.get('actual')}, threshold {condition.get('threshold')})"
                )
    counts = " ".join(f"{kind}={count}" for kind, count in issues["by_type"].items())
    lines.append(f"new code issues: {issues['total']}" + (f" ({counts})" if counts else ""))
    shown = issues["items"] if full else issues["items"][:5]
    for item in shown:
        location = item.get("component") or ""
        if item.get("line"):
            location += f":{item['line']}"
        lines.append(
            f"  [{item.get('severity')}/{item.get('type')}] {location} "
            f"{item.get('rule')}: {item.get('message')}"
        )
        lines.extend(_snippet_lines(item.get("snippet")))
    if not full and len(issues["items"]) > 5:
        lines.append(f"  ... {len(issues['items']) - 5} more (use --full)")
    if report.get("degraded"):
        lines.append(f"degraded: {report.get('degraded_reason')}")
    lines.append(f"verdict: {report['verdict']} (exit {exit_code})")
    return "\n".join(lines)


def render_project_text(data: dict[str, Any]) -> str:
    gate = data.get("gate") or {}
    lines = [f"project: {data['project_key']}" + (f"  branch {data['branch']}" if data.get("branch") else "")]
    lines.append(f"gate: {gate.get('status')}")
    for condition in gate.get("conditions") or []:
        lines.append(
            f"  {condition['metric']}: {condition['status']} "
            f"(actual {condition.get('actual')}, threshold {condition.get('threshold')})"
        )
    measures = data.get("measures") or {}
    if measures:
        lines.append("measures: " + ", ".join(f"{name}={value}" for name, value in measures.items()))
    lines.append(f"unresolved issues: {data['unresolved_issues']}")
    if data.get("degraded"):
        lines.append(f"degraded: {data.get('degraded_reason')}")
    return "\n".join(lines)


def render_issues_text(data: dict[str, Any]) -> str:
    lines = [
        f"project: {data['project_key']}"
        + (f"  branch {data['branch']}" if data.get("branch") else ""),
        f"unresolved issues: {data['total']}",
    ]
    note = _local_note(data)
    if note:
        lines.append(note)
    items = data.get("items") or []
    for item in items:
        location = item.get("component") or ""
        if item.get("line"):
            location += f":{item['line']}"
        lines.append(
            f"  [{item.get('severity')}/{item.get('type')}] {location} "
            f"{item.get('rule')}: {item.get('message')}"
        )
        lines.extend(_snippet_lines(item.get("snippet")))
    if data.get("degraded"):
        lines.append(f"degraded: {data.get('degraded_reason')}")
    return "\n".join(lines)
