import json

from sak.cli import main
from sak.digest import REPORT_SCHEMA

SONAR_TOKEN = "sonar-token-for-tests-9876"
GITHUB_TOKEN = "github-token-for-tests-5432"


def _servers(serve, handler_factory, gate_status="OK", conclusion="success"):
    sonar_routes = {
        "/api/server/version": lambda q: (200, "10.4.1", "text/plain"),
        "/api/system/status": lambda q: (200, {"status": "UP", "edition": "Developer"}),
        "/api/qualitygates/project_status": lambda q: (
            200,
            {
                "projectStatus": {
                    "status": gate_status,
                    "conditions": [
                        {
                            "metricKey": "new_coverage",
                            "status": "OK" if gate_status == "OK" else "ERROR",
                            "actualValue": "88.0",
                            "errorThreshold": "80",
                        }
                    ],
                }
            },
        ),
        "/api/issues/search": lambda q: (
            200,
            {
                "total": 2,
                "issues": [
                    {
                        "key": "k1",
                        "rule": "python:S1234",
                        "severity": "MAJOR",
                        "type": "BUG",
                        "component": "proj:src/a.py",
                        "line": 1,
                        "message": "first",
                    },
                    {
                        "key": "k2",
                        "rule": "python:S9999",
                        "severity": "MINOR",
                        "type": "CODE_SMELL",
                        "component": "proj:src/b.py",
                        "line": 2,
                        "message": "second",
                    },
                ],
            },
        ),
    }
    github_routes = {
        "/repos/o/r/pulls/1": lambda q: (200, {"head": {"sha": "abc123"}}),
        "/repos/o/r/commits/abc123/check-runs": lambda q: (
            200,
            {
                "total_count": 2,
                "check_runs": [
                    {"name": "SonarQube Quality Gate", "status": "completed", "conclusion": conclusion},
                    {"name": "build", "status": "completed", "conclusion": "success"},
                ],
            },
        ),
    }
    return serve(handler_factory(sonar_routes)), serve(handler_factory(github_routes))


def test_report_json_pass(serve, handler_factory, configure, capsys):
    sonar_base, gh_base = _servers(serve, handler_factory)
    configure(sonar_base, gh_base)

    exit_code = main(["report", "--repo", "o/r", "--pr", "1", "--json"])
    out = capsys.readouterr().out
    data = json.loads(out)

    assert exit_code == 0
    assert data["schema"] == REPORT_SCHEMA
    assert data["verdict"] == "pass"
    assert SONAR_TOKEN not in out
    assert GITHUB_TOKEN not in out


def test_report_exit_1_on_gate_error(serve, handler_factory, configure, capsys):
    sonar_base, gh_base = _servers(serve, handler_factory, gate_status="ERROR", conclusion="failure")
    configure(sonar_base, gh_base)

    exit_code = main(["report", "--repo", "o/r", "--pr", "1"])
    out = capsys.readouterr().out

    assert exit_code == 1
    assert "verdict: fail" in out
    assert "gate: ERROR" in out
    assert "new code issues: 2" in out


def test_report_human_truncates_issues(serve, handler_factory, configure, capsys):
    sonar_base, gh_base = _servers(serve, handler_factory)
    configure(sonar_base, gh_base)

    exit_code = main(["report", "--repo", "o/r", "--pr", "1"])
    out = capsys.readouterr().out

    assert exit_code == 0
    assert "src/a.py:1" in out
    assert "degraded:" not in out


def test_report_records_history_snapshot(serve, handler_factory, configure, capsys):
    from sak.history import HistoryStore

    sonar_base, gh_base = _servers(serve, handler_factory)
    configure(sonar_base, gh_base)

    assert main(["report", "--repo", "o/r", "--pr", "1", "--json"]) == 0
    capsys.readouterr()

    with HistoryStore() as store:
        latest = store.latest_pr("o/r", 1)
        assert latest is not None
        assert latest["verdict"] == "pass"


def test_report_no_cache_skips_history(serve, handler_factory, configure, capsys):
    from sak.history import HistoryStore

    sonar_base, gh_base = _servers(serve, handler_factory)
    configure(sonar_base, gh_base)

    assert main(["report", "--repo", "o/r", "--pr", "1", "--json", "--no-cache"]) == 0
    capsys.readouterr()

    with HistoryStore() as store:
        assert store.snapshot_count() == 0


def test_report_requires_mapping(serve, handler_factory, configure, capsys):
    sonar_base, gh_base = _servers(serve, handler_factory)
    configure(sonar_base, gh_base, projects={})

    exit_code = main(["report", "--repo", "o/r", "--pr", "1", "--json"])
    err = capsys.readouterr().err

    assert exit_code == 2
    assert "no Sonar project mapped" in err
