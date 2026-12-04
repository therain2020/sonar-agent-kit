import pytest

from sak.http import HttpClient, HttpError
from sak.sonar import SonarClient, SonarError


def make_client(base):
    return SonarClient(HttpClient({"127.0.0.1"}), base, token="tok")


def test_capabilities_community_edition(serve, handler_factory):
    routes = {
        "/api/server/version": lambda q: (200, "10.4.0.87286", "text/plain"),
        "/api/system/status": lambda q: (200, {"status": "UP", "edition": "Community"}),
    }
    client = make_client(serve(handler_factory(routes)))
    caps = client.capabilities()
    assert caps.version == "10.4.0.87286"
    assert caps.edition == "community"
    assert caps.pr_analysis is False
    assert caps.cloud is False


def test_capabilities_restricted_status_is_unknown(serve, handler_factory):
    routes = {
        "/api/server/version": lambda q: (200, "9.9.1", "text/plain"),
        "/api/system/status": lambda q: (403, {"errors": [{"msg": "admin only"}]}),
    }
    client = make_client(serve(handler_factory(routes)))
    caps = client.capabilities()
    assert caps.version == "9.9.1"
    assert caps.edition is None
    assert caps.pr_analysis is None


def test_quality_gate_conditions(serve, handler_factory):
    routes = {
        "/api/qualitygates/project_status": lambda q: (
            200,
            {
                "projectStatus": {
                    "status": "ERROR",
                    "conditions": [
                        {
                            "metricKey": "new_coverage",
                            "status": "ERROR",
                            "actualValue": "62.0",
                            "errorThreshold": "80",
                            "comparator": "LT",
                        }
                    ],
                }
            },
        )
    }
    client = make_client(serve(handler_factory(routes)))
    gate = client.quality_gate("proj", pull_request=12)
    assert gate["status"] == "ERROR"
    assert gate["conditions"][0]["metric"] == "new_coverage"
    assert gate["conditions"][0]["threshold"] == "80"


def test_quality_gate_missing_analysis_is_none(serve, handler_factory):
    routes = {"/api/qualitygates/project_status": lambda q: (200, {"projectStatus": {}})}
    client = make_client(serve(handler_factory(routes)))
    assert client.quality_gate("proj")["status"] == "NONE"


def test_issues_pagination_and_compaction(serve, handler_factory):
    def page_one(query):
        return 200, {
            "total": 3,
            "issues": [
                {
                    "key": "A",
                    "rule": "python:S1",
                    "severity": "MAJOR",
                    "type": "BUG",
                    "component": "proj:src/x.py",
                    "line": 42,
                    "message": "bad",
                },
                {
                    "key": "B",
                    "rule": "python:S2",
                    "severity": "MINOR",
                    "type": "CODE_SMELL",
                    "component": "proj:src/y.py",
                    "message": "meh",
                },
            ],
        }

    def page_two(query):
        assert query["p"] == "2"
        return 200, {
            "total": 3,
            "issues": [
                {
                    "key": "C",
                    "rule": "python:S3",
                    "severity": "CRITICAL",
                    "type": "VULNERABILITY",
                    "component": "proj:src/z.py",
                    "line": 7,
                    "message": "oops",
                }
            ],
        }

    routes = {"/api/issues/search": lambda q: page_one(q) if q["p"] == "1" else page_two(q)}
    client = make_client(serve(handler_factory(routes)))
    data = client.issues("proj", limit=10)
    assert data["total"] == 3
    assert [item["key"] for item in data["items"]] == ["A", "B", "C"]
    assert data["items"][0]["component"] == "src/x.py"


def test_issue_stats_from_facets(serve, handler_factory):
    def search(query):
        assert query["facets"] == "types,severities"
        return 200, {
            "total": 42,
            "issues": [],
            "facets": [
                {
                    "property": "types",
                    "values": [
                        {"val": "BUG", "count": 20},
                        {"val": "CODE_SMELL", "count": 22},
                    ],
                },
                {
                    "property": "severities",
                    "values": [
                        {"val": "MAJOR", "count": 30},
                        {"val": "MINOR", "count": 12},
                    ],
                },
            ],
        }

    client = make_client(serve(handler_factory({"/api/issues/search": search})))
    stats = client.issue_stats("proj")
    assert stats["total"] == 42
    assert stats["by_type"] == {"BUG": 20, "CODE_SMELL": 22}
    assert stats["by_severity"] == {"MAJOR": 30, "MINOR": 12}


def test_http_error_surfaces_status(serve, handler_factory):
    routes = {"/api/qualitygates/project_status": lambda q: (400, {"errors": [{"msg": "nope"}]})}
    client = make_client(serve(handler_factory(routes)))
    with pytest.raises(SonarError) as excinfo:
        client.quality_gate("proj", pull_request=1)
    assert isinstance(excinfo.value, HttpError)
    assert excinfo.value.status == 400
