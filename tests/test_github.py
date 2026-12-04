import pytest

from sak.ci.base import aggregate_checks, classify_scope
from sak.ci.github import GitHubProvider
from sak.http import HttpClient


def make_provider(base, patterns=("*sonar*",)):
    return GitHubProvider(
        HttpClient({"127.0.0.1"}), api_base=base, token="tok", patterns=list(patterns)
    )


def test_pr_identity(serve, handler_factory):
    routes = {
        "/repos/o/r/pulls/7": lambda q: (
            200,
            {"head": {"sha": "abc123"}, "html_url": "https://github.com/o/r/pull/7", "title": "t"},
        )
    }
    provider = make_provider(serve(handler_factory(routes)))
    identity = provider.pr_identity("o/r", 7)
    assert identity.head_sha == "abc123"
    assert identity.url.endswith("/pull/7")


def test_check_runs_scopes(serve, handler_factory):
    routes = {
        "/repos/o/r/commits/abc123/check-runs": lambda q: (
            200,
            {
                "total_count": 3,
                "check_runs": [
                    {"name": "SonarQube Quality Gate", "status": "completed", "conclusion": "failure"},
                    {"name": "build", "status": "completed", "conclusion": "success"},
                    {"name": "SonarCloud", "status": "in_progress", "conclusion": ""},
                ],
            },
        )
    }
    provider = make_provider(serve(handler_factory(routes)))
    checks = provider.check_runs("o/r", "abc123")
    assert [check["scope"] for check in checks] == ["sonar", "context", "sonar"]
    assert aggregate_checks(checks) == "failure"
    assert aggregate_checks([check for check in checks if check["scope"] == "sonar"]) == "failure"


def test_check_runs_pagination(serve, handler_factory):
    def route(query):
        page = int(query["page"])
        if page == 1:
            return 200, {
                "total_count": 2,
                "check_runs": [{"name": "a", "status": "completed", "conclusion": "success"}],
            }
        return 200, {
            "total_count": 2,
            "check_runs": [{"name": "b", "status": "completed", "conclusion": "success"}],
        }

    routes = {"/repos/o/r/commits/sha/check-runs": route}
    provider = make_provider(serve(handler_factory(routes)))
    assert [check["name"] for check in provider.check_runs("o/r", "sha")] == ["a", "b"]


@pytest.mark.parametrize(
    ("checks", "expected"),
    [
        ([], "none"),
        ([{"status": "queued", "conclusion": ""}], "pending"),
        ([{"status": "completed", "conclusion": "success"}], "success"),
        ([{"status": "completed", "conclusion": "neutral"}], "success"),
        (
            [
                {"status": "completed", "conclusion": "timed_out"},
                {"status": "in_progress", "conclusion": ""},
            ],
            "failure",
        ),
    ],
)
def test_aggregate_checks(checks, expected):
    assert aggregate_checks(checks) == expected


def test_classify_scope_patterns():
    assert classify_scope("SonarQube Quality Gate", ["*sonar*"]) == "sonar"
    assert classify_scope("SonarCloud", ["*sonar*"]) == "sonar"
    assert classify_scope("build", ["*sonar*"]) == "context"
    assert classify_scope("sonar-tests", ["*sonar*"]) == "sonar"
