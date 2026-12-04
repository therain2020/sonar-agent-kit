"""Shared CI abstractions: provider protocol, check aggregation, scope matching."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from typing import Any, Protocol, Sequence

FAILURE_CONCLUSIONS = frozenset(
    {"failure", "cancelled", "timed_out", "action_required", "stale", "startup_failure"}
)
PENDING_STATUSES = frozenset(
    {"queued", "in_progress", "waiting", "pending", "requested", "expected"}
)


class CIError(RuntimeError):
    pass


@dataclass(frozen=True)
class PrIdentity:
    repo: str
    number: int
    head_sha: str
    head_ref: str = ""
    url: str = ""
    title: str = ""


class CIProvider(Protocol):
    def pr_identity(self, repo: str, pr: int) -> PrIdentity: ...

    def check_runs(self, repo: str, sha: str) -> list[dict[str, Any]]: ...


def aggregate_checks(checks: Sequence[dict[str, Any]]) -> str:
    """Fold a list of checks into ``failure`` / ``pending`` / ``success`` / ``none``."""
    if not checks:
        return "none"
    if any(check.get("conclusion") in FAILURE_CONCLUSIONS for check in checks):
        return "failure"
    if any(check.get("status") in PENDING_STATUSES for check in checks):
        return "pending"
    return "success"


def classify_scope(name: str, patterns: Sequence[str]) -> str:
    """Return ``sonar`` when the check name matches a configured pattern."""
    lowered = (name or "").lower()
    for pattern in patterns:
        if fnmatch.fnmatch(lowered, pattern.lower()):
            return "sonar"
    return "context"
