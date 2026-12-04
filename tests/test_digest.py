import pytest

from sak.digest import (
    ISSUES_SCHEMA,
    PROJECT_SCHEMA,
    REPORT_SCHEMA,
    build_issues,
    build_project,
    build_report,
    decide_verdict,
)


@pytest.mark.parametrize(
    ("gate", "check_state", "error", "verdict", "code"),
    [
        ("OK", "success", None, "pass", 0),
        ("OK", "pending", None, "pass", 0),
        ("OK", "none", None, "pass", 0),
        ("ERROR", "success", None, "fail", 1),
        ("ERROR", "none", None, "fail", 1),
        ("OK", "failure", None, "fail", 1),
        ("NONE", "success", None, "unknown", 2),
        (None, "success", "boom", "unknown", 2),
    ],
)
def test_decide_verdict_table(gate, check_state, error, verdict, code):
    assert decide_verdict(gate, check_state, error) == (verdict, code)


def _github_routes(conclusion="success", names=("SonarQube Quality Gate", "build")):
    return {
        "/repos/o/r/pulls/1": lambda q: (200, {"head": {"sha": "abc123"}}),
        "/repos/o/r/commits/abc123/check-runs": lambda q: (
            200,
            {
                "total_count": len(names),
                "check_runs": [
                    {
                        "name": name,
                        "status": "completed" if conclusion else "in_progress",
                        "conclusion": conclusion,
                    }
                    for name in names
                ],
            },
        ),
    }


def _sonar_routes(gate_status="OK"):
    def gate(query):
        return (
            200,
            {
                "projectStatus": {
                    "status": gate_status,
                    "conditions": [
                        {
                            "metricKey": "new_coverage",
                            "status": "OK",
                            "actualValue": "88.0",
                            "errorThreshold": "80",
                        }
                    ],
                }
            },
        )

    def issues(query):
        assert query["pullRequest"] == "1"
        return 200, {
            "total": 1,
            "issues": [
                {
                    "key": "k1",
                    "rule": "python:S1234",
                    "severity": "MAJOR",
                    "type": "BUG",
                    "component": "proj:src/x.py",
                    "line": 42,
                    "message": "bug here",
                }
            ],
        }

    return {
        "/api/server/version": lambda q: (200, "10.4.1.88267", "text/plain"),
        "/api/system/status": lambda q: (200, {"status": "UP", "edition": "Developer"}),
        "/api/qualitygates/project_status": gate,
        "/api/issues/search": issues,
    }


def test_build_report_pass(serve, handler_factory, configure):
    sonar_base = serve(handler_factory(_sonar_routes()))
    gh_base = serve(handler_factory(_github_routes()))
    configure(sonar_base, gh_base)

    report, code = build_report("o/r", 1)

    assert code == 0
    assert report["schema"] == REPORT_SCHEMA
    assert report["verdict"] == "pass"
    assert report["commit"] == "abc123"
    assert report["ci"]["state"] == "success"
    assert report["ci"]["sonar_check_state"] == "success"
    assert report["ci"]["checks"][0]["scope"] == "sonar"
    assert report["sonar"]["gate"]["status"] == "OK"
    assert report["sonar"]["new_code_issues"]["total"] == 1
    assert report["sonar"]["new_code_issues"]["by_type"] == {"BUG": 1}
    assert report["sonar"]["new_code_issues"]["items"][0]["component"] == "src/x.py"
    assert report["degraded"] is False
    assert report["degraded_reason"] is None


def test_build_report_failure(serve, handler_factory, configure):
    sonar_base = serve(handler_factory(_sonar_routes("ERROR")))
    gh_base = serve(handler_factory(_github_routes("failure")))
    configure(sonar_base, gh_base)

    report, code = build_report("o/r", 1)
    assert code == 1
    assert report["verdict"] == "fail"


def test_build_report_gate_only_when_no_sonar_check(serve, handler_factory, configure):
    sonar_base = serve(handler_factory(_sonar_routes("OK")))
    gh_base = serve(handler_factory(_github_routes("success", names=("build",))))
    configure(sonar_base, gh_base)

    report, code = build_report("o/r", 1)
    assert report["ci"]["sonar_check_state"] == "none"
    assert report["ci"]["checks"][0]["scope"] == "context"
    assert report["verdict"] == "pass"
    assert code == 0


def test_build_report_community_degrades(serve, handler_factory, configure):
    def gate(query):
        if "pullRequest" in query:
            return 400, {"errors": [{"msg": "pullRequest requires Developer Edition"}]}
        return 200, {"projectStatus": {"status": "OK", "conditions": []}}

    def issues(query):
        if "pullRequest" in query or "inNewCodePeriod" in query:
            return 400, {"errors": [{"msg": "not supported"}]}
        if "sinceLeakPeriod" in query:
            return 200, {
                "total": 1,
                "issues": [
                    {
                        "key": "k2",
                        "rule": "python:S2222",
                        "severity": "MINOR",
                        "type": "CODE_SMELL",
                        "component": "proj:src/z.py",
                        "line": 3,
                        "message": "smell",
                    }
                ],
            }
        return 200, {"total": 0, "issues": []}

    sonar_routes = {
        "/api/server/version": lambda q: (200, "9.9.1.69595", "text/plain"),
        "/api/system/status": lambda q: (200, {"status": "UP", "edition": "Community"}),
        "/api/qualitygates/project_status": gate,
        "/api/issues/search": issues,
    }
    sonar_base = serve(handler_factory(sonar_routes))
    gh_base = serve(handler_factory(_github_routes("success")))
    configure(sonar_base, gh_base)

    report, code = build_report("o/r", 1)
    assert code == 0
    assert report["verdict"] == "pass"
    assert report["degraded"] is True
    assert "Community" in report["degraded_reason"]
    assert report["sonar"]["gate"]["status"] == "OK"
    assert report["sonar"]["new_code_issues"]["total"] == 1


def test_build_report_sonar_error_is_unknown(serve, handler_factory, configure):
    sonar_routes = _sonar_routes()
    sonar_routes["/api/qualitygates/project_status"] = lambda q: (500, {"error": "boom"})
    sonar_base = serve(handler_factory(sonar_routes))
    gh_base = serve(handler_factory(_github_routes("success")))
    configure(sonar_base, gh_base)

    report, code = build_report("o/r", 1)
    assert code == 2
    assert report["verdict"] == "unknown"
    assert report["sonar"]["gate"] is None
    assert report["sonar"]["error"]


def test_build_project(serve, handler_factory, configure):
    routes = {
        "/api/server/version": lambda q: (200, "10.4.1", "text/plain"),
        "/api/system/status": lambda q: (200, {"status": "UP", "edition": "Developer"}),
        "/api/qualitygates/project_status": lambda q: (
            200,
            {"projectStatus": {"status": "OK", "conditions": []}},
        ),
        "/api/measures/component": lambda q: (
            200,
            {
                "component": {
                    "measures": [
                        {"metric": "new_coverage", "value": "61.2"},
                        {"metric": "coverage", "value": "84.0"},
                    ]
                }
            },
        ),
        "/api/issues/search": lambda q: (200, {"total": 5, "issues": []}),
    }
    configure(serve(handler_factory(routes)))

    data = build_project("proj")
    assert data["schema"] == PROJECT_SCHEMA
    assert data["gate"]["status"] == "OK"
    assert data["measures"] == {"new_coverage": "61.2", "coverage": "84.0"}
    assert data["unresolved_issues"] == 5
    assert data["degraded"] is False


def test_build_issues_branch_fallback(serve, handler_factory, configure):
    def issues(query):
        if "branch" in query:
            return 400, {"errors": [{"msg": "branch requires Developer Edition"}]}
        assert query["types"] == "BUG"
        return 200, {
            "total": 1,
            "issues": [
                {
                    "key": "k1",
                    "rule": "python:S1",
                    "severity": "BLOCKER",
                    "type": "BUG",
                    "component": "proj:src/a.py",
                    "line": 9,
                    "message": "boom",
                }
            ],
        }

    routes = {
        "/api/server/version": lambda q: (200, "9.9.1", "text/plain"),
        "/api/system/status": lambda q: (200, {"status": "UP", "edition": "Community"}),
        "/api/issues/search": issues,
    }
    configure(serve(handler_factory(routes)))

    data = build_issues("proj", types=["BUG"], branch="feature/x")
    assert data["schema"] == ISSUES_SCHEMA
    assert data["degraded"] is True
    assert data["branch"] is None
    assert data["total"] == 1
    assert data["by_severity"] == {"BLOCKER": 1}


def test_build_report_requires_project_mapping(serve, handler_factory, configure, sak_env):
    sonar_base = serve(handler_factory(_sonar_routes()))
    configure(sonar_base, "http://127.0.0.1:1", projects={})

    from sak.digest import DigestError

    with pytest.raises(DigestError):
        build_report("o/r", 1)
