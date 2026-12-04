"""Local SQLite snapshot store for the dashboard.

Only issue metadata is stored (rule, severity, component, line, message) -
never source snippets. The database lives under the user's local app data
directory and is never sent anywhere.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import history_path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    host TEXT,
    repo TEXT,
    project_key TEXT NOT NULL,
    branch TEXT,
    pull_request INTEGER,
    analysis_id TEXT,
    gate_status TEXT,
    measures_json TEXT,
    issues_total INTEGER NOT NULL DEFAULT 0,
    by_type_json TEXT,
    stats_json TEXT,
    degraded INTEGER NOT NULL DEFAULT 0,
    verdict TEXT
);
CREATE INDEX IF NOT EXISTS idx_snapshots_project ON snapshots (project_key, id);
CREATE INDEX IF NOT EXISTS idx_snapshots_pr ON snapshots (repo, pull_request, id);
CREATE TABLE IF NOT EXISTS issues (
    snapshot_id INTEGER NOT NULL REFERENCES snapshots (id) ON DELETE CASCADE,
    key TEXT,
    rule TEXT,
    severity TEXT,
    type TEXT,
    component TEXT,
    line INTEGER,
    message TEXT,
    snippet_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_issues_snapshot ON issues (snapshot_id);
CREATE TABLE IF NOT EXISTS ci_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    repo TEXT,
    commit_sha TEXT,
    state TEXT,
    sonar_state TEXT,
    checks_json TEXT
);
"""

_MAX_ISSUES_PER_SNAPSHOT = 1000


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class HistoryStore:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else history_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        issue_columns = {
            row[1] for row in self._conn.execute("PRAGMA table_info(issues)").fetchall()
        }
        if "snippet_json" not in issue_columns:
            self._conn.execute("ALTER TABLE issues ADD COLUMN snippet_json TEXT")
        snapshot_columns = {
            row[1] for row in self._conn.execute("PRAGMA table_info(snapshots)").fetchall()
        }
        if "stats_json" not in snapshot_columns:
            self._conn.execute("ALTER TABLE snapshots ADD COLUMN stats_json TEXT")
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "HistoryStore":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    # -- writes ---------------------------------------------------------

    def record_report(self, report: dict[str, Any]) -> int:
        sonar = report.get("sonar") or {}
        gate = sonar.get("gate") or {}
        issues = sonar.get("new_code_issues") or {}
        snapshot_id = self._insert_snapshot(
            created_at=report.get("generated_at") or _now(),
            host=sonar.get("host"),
            repo=report.get("repo"),
            project_key=sonar.get("project_key") or "",
            branch=None,
            pull_request=report.get("pr"),
            analysis_id=sonar.get("analysis_id"),
            gate_status=gate.get("status"),
            measures_json=None,
            issues_total=int(issues.get("total") or 0),
            by_type=issues.get("by_type") or {},
            stats=sonar.get("stats"),
            degraded=bool(report.get("degraded")),
            verdict=report.get("verdict"),
        )
        self._insert_issues(snapshot_id, issues.get("items") or [])
        ci = report.get("ci") or {}
        self._conn.execute(
            "INSERT INTO ci_runs (created_at, repo, commit_sha, state, sonar_state, checks_json)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                report.get("generated_at") or _now(),
                report.get("repo"),
                report.get("commit"),
                ci.get("state"),
                ci.get("sonar_check_state"),
                json.dumps(ci.get("checks") or []),
            ),
        )
        self._conn.commit()
        return snapshot_id

    def record_project(self, project: dict[str, Any]) -> int:
        gate = project.get("gate") or {}
        items = project.get("items") or []
        snapshot_id = self._insert_snapshot(
            created_at=project.get("generated_at") or _now(),
            host=project.get("host"),
            repo=None,
            project_key=project.get("project_key") or "",
            branch=project.get("branch"),
            pull_request=None,
            analysis_id=None,
            gate_status=gate.get("status"),
            measures_json=json.dumps(project.get("measures") or {}, sort_keys=True),
            issues_total=int(project.get("unresolved_issues") or 0),
            by_type=project.get("by_type") or {},
            stats=project.get("stats"),
            degraded=bool(project.get("degraded")),
            verdict=None,
        )
        self._insert_issues(snapshot_id, items)
        self._conn.commit()
        return snapshot_id

    def _insert_snapshot(
        self,
        *,
        created_at: str,
        host: str | None,
        repo: str | None,
        project_key: str,
        branch: str | None,
        pull_request: int | None,
        analysis_id: str | None,
        gate_status: str | None,
        measures_json: str | None,
        issues_total: int,
        by_type: dict[str, int],
        stats: dict[str, Any] | None,
        degraded: bool,
        verdict: str | None,
    ) -> int:
        cursor = self._conn.execute(
            "INSERT INTO snapshots (created_at, host, repo, project_key, branch, pull_request,"
            " analysis_id, gate_status, measures_json, issues_total, by_type_json, stats_json,"
            " degraded, verdict)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                created_at,
                host,
                repo,
                project_key,
                branch,
                pull_request,
                analysis_id,
                gate_status,
                measures_json,
                issues_total,
                json.dumps(by_type, sort_keys=True),
                json.dumps(stats, sort_keys=True) if stats else None,
                int(degraded),
                verdict,
            ),
        )
        return int(cursor.lastrowid or 0)

    def _insert_issues(self, snapshot_id: int, items: list[dict[str, Any]]) -> None:
        rows = [
            (
                snapshot_id,
                item.get("key"),
                item.get("rule"),
                item.get("severity"),
                item.get("type"),
                item.get("component"),
                item.get("line"),
                item.get("message"),
                json.dumps(item["snippet"]) if item.get("snippet") else None,
            )
            for item in items[:_MAX_ISSUES_PER_SNAPSHOT]
        ]
        if rows:
            self._conn.executemany(
                "INSERT INTO issues"
                " (snapshot_id, key, rule, severity, type, component, line, message, snippet_json)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )

    # -- reads ----------------------------------------------------------

    def projects(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT project_key, gate_status, issues_total, verdict, degraded, created_at, branch"
            " FROM snapshots WHERE id IN (SELECT MAX(id) FROM snapshots GROUP BY project_key)"
            " ORDER BY project_key"
        ).fetchall()
        return [dict(row) for row in rows]

    def history(self, project_key: str, limit: int = 100) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT id, created_at, branch, gate_status, measures_json, issues_total,"
            " degraded, repo, pull_request"
            " FROM snapshots WHERE project_key = ? ORDER BY id DESC LIMIT ?",
            (project_key, limit),
        ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def pull_requests(self, project_key: str | None = None) -> list[dict[str, Any]]:
        """Latest snapshot per recorded pull request, newest first."""
        filter_clause = " AND s.project_key = ?" if project_key else ""
        params: tuple[Any, ...] = (project_key,) if project_key else ()
        rows = self._conn.execute(
            "SELECT s.repo, s.pull_request, s.project_key, s.gate_status, s.issues_total,"
            " s.verdict, s.created_at, s.degraded FROM snapshots s"
            " WHERE s.pull_request IS NOT NULL AND s.id IN ("
            "  SELECT MAX(id) FROM snapshots WHERE pull_request IS NOT NULL"
            "  GROUP BY repo, pull_request)"
            + filter_clause
            + " ORDER BY s.id DESC LIMIT 50",
            params,
        ).fetchall()
        return [dict(row) for row in rows]

    def latest(self, project_key: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM snapshots WHERE project_key = ? ORDER BY id DESC LIMIT 1",
            (project_key,),
        ).fetchone()
        return dict(row) if row else None

    def snapshot_by_id(self, snapshot_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM snapshots WHERE id = ?", (int(snapshot_id),)
        ).fetchone()
        return dict(row) if row else None

    def previous(
        self, project_key: str, before_id: int
    ) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM snapshots WHERE project_key = ? AND id < ?"
            " ORDER BY id DESC LIMIT 1",
            (project_key, before_id),
        ).fetchone()
        return dict(row) if row else None

    def issues_for(self, snapshot_id: int) -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in self._conn.execute(
                "SELECT key, rule, severity, type, component, line, message, snippet_json"
                " FROM issues WHERE snapshot_id = ? ORDER BY severity, component",
                (snapshot_id,),
            )
        ]

    def latest_pr(self, repo: str, pull_request: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM snapshots WHERE repo = ? AND pull_request = ? ORDER BY id DESC LIMIT 1",
            (repo, int(pull_request)),
        ).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["issues"] = [
            dict(issue)
            for issue in self._conn.execute(
                "SELECT key, rule, severity, type, component, line, message, snippet_json"
                " FROM issues WHERE snapshot_id = ? ORDER BY severity, component",
                (data["id"],),
            )
        ]
        return data

    def snapshot_count(self) -> int:
        row = self._conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()
        return int(row[0]) if row else 0
