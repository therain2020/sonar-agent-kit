import json

from sak.history import HistoryStore

SAMPLE_REPORT = {
    "generated_at": "2026-12-04T10:00:00Z",
    "repo": "o/r",
    "pr": 1,
    "commit": "abc123",
    "ci": {
        "state": "success",
        "sonar_check_state": "success",
        "checks": [{"name": "SonarQube Quality Gate", "scope": "sonar", "conclusion": "success"}],
    },
    "sonar": {
        "host": "https://sonar.internal",
        "project_key": "proj",
        "analysis_id": None,
        "gate": {"status": "OK", "conditions": []},
        "new_code_issues": {
            "total": 2,
            "by_type": {"BUG": 1, "CODE_SMELL": 1},
            "items": [
                {
                    "key": "k1",
                    "rule": "python:S1",
                    "severity": "MAJOR",
                    "type": "BUG",
                    "component": "src/a.py",
                    "line": 3,
                    "message": "bug",
                    "snippet": {
                        "from": 1,
                        "to": 4,
                        "line": 3,
                        "lines": [
                            {"line": 1, "code": "def handler():"},
                            {"line": 2, "code": "    payload = request.json()"},
                            {"line": 3, "code": "    db.execute(payload['sql'])"},
                            {"line": 4, "code": "    return ok()"},
                        ],
                    },
                },
                {
                    "key": "k2",
                    "rule": "python:S2",
                    "severity": "MINOR",
                    "type": "CODE_SMELL",
                    "component": "src/b.py",
                    "line": 9,
                    "message": "smell",
                },
            ],
        },
    },
    "verdict": "pass",
    "degraded": False,
}

SAMPLE_PROJECT = {
    "generated_at": "2026-12-04T11:00:00Z",
    "host": "https://sonar.internal",
    "project_key": "proj",
    "branch": "main",
    "gate": {"status": "ERROR", "conditions": []},
    "measures": {"new_coverage": "61.2", "coverage": "84.0"},
    "unresolved_issues": 7,
    "by_type": {"CODE_SMELL": 1},
    "stats": {
        "total": 7,
        "by_type": {"BUG": 2, "CODE_SMELL": 5},
        "by_severity": {"MAJOR": 6, "MINOR": 1},
    },
    "items": [
        {
            "key": "p1",
            "rule": "typescript:S1854",
            "severity": "MAJOR",
            "type": "CODE_SMELL",
            "component": "src/p.ts",
            "line": 5,
            "message": "Remove this useless assignment",
            "snippet": {
                "from": 4,
                "to": 6,
                "line": 5,
                "lines": [
                    {"line": 4, "code": "const total = 0"},
                    {"line": 5, "code": "const unused = compute()"},
                    {"line": 6, "code": "return total"},
                ],
            },
        }
    ],
    "degraded": False,
}


def test_record_report_and_read_back(sak_env):
    with HistoryStore() as store:
        snapshot_id = store.record_report(SAMPLE_REPORT)
        assert snapshot_id > 0

        projects = store.projects()
        assert len(projects) == 1
        assert projects[0]["project_key"] == "proj"
        assert projects[0]["gate_status"] == "OK"
        assert projects[0]["issues_total"] == 2

        latest = store.latest_pr("o/r", 1)
        assert latest is not None
        assert latest["verdict"] == "pass"
        assert latest["pull_request"] == 1
        assert [issue["rule"] for issue in latest["issues"]] == ["python:S1", "python:S2"]
        snippet = json.loads(latest["issues"][0]["snippet_json"])
        assert snippet["line"] == 3
        assert latest["issues"][1]["snippet_json"] is None
        assert store.snapshot_count() == 1


def test_record_project_measures(sak_env):
    with HistoryStore() as store:
        store.record_project(SAMPLE_PROJECT)
        latest = store.latest("proj")
        assert latest is not None
        assert latest["branch"] == "main"
        assert latest["gate_status"] == "ERROR"
        assert '"new_coverage": "61.2"' in latest["measures_json"]
        assert latest["issues_total"] == 7
        issues = store.issues_for(latest["id"])
        assert issues[0]["rule"] == "typescript:S1854"
        assert issues[0]["snippet_json"]
        stored_stats = json.loads(latest["stats_json"])
        assert stored_stats["by_type"]["BUG"] == 2


def test_history_order_and_latest_project(sak_env):
    with HistoryStore() as store:
        store.record_project(SAMPLE_PROJECT)
        newer = dict(SAMPLE_PROJECT)
        newer["generated_at"] = "2026-12-04T12:00:00Z"
        newer["gate"] = {"status": "OK", "conditions": []}
        store.record_project(newer)

        snapshots = store.history("proj")
        assert [snapshot["gate_status"] for snapshot in snapshots] == ["ERROR", "OK"]
        assert store.projects()[0]["gate_status"] == "OK"


def test_pull_request_listing(sak_env):
    with HistoryStore() as store:
        store.record_report(SAMPLE_REPORT)
        prs = store.pull_requests()
        assert len(prs) == 1
        assert prs[0]["repo"] == "o/r"
        assert prs[0]["pull_request"] == 1
        assert prs[0]["verdict"] == "pass"
        assert store.pull_requests("proj")[0]["repo"] == "o/r"
        assert store.pull_requests("other") == []


def test_unknown_project_returns_none(sak_env):
    with HistoryStore() as store:
        assert store.latest("missing") is None
        assert store.latest_pr("o/r", 99) is None
        assert store.history("missing") == []
