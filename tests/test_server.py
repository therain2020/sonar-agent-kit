import json
import threading
import urllib.error
import urllib.request

import pytest

from sak import config
from sak.history import HistoryStore
from sak.server import create_server

from test_history import SAMPLE_PROJECT, SAMPLE_REPORT


def _get(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=5) as response:
            return response.status, dict(response.headers), response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode("utf-8")


@pytest.fixture
def dashboard(sak_env):
    with HistoryStore() as store:
        store.record_report(SAMPLE_REPORT)
        store.record_project(SAMPLE_PROJECT)
    httpd = create_server(0, config.history_path())
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", httpd
    httpd.shutdown()
    httpd.server_close()


def test_binds_loopback_only(sak_env):
    with pytest.raises(ValueError):
        create_server(0, config.history_path(), host="0.0.0.0")


def test_index_and_security_headers(dashboard):
    base, _ = dashboard
    status, headers, body = _get(base, "/")
    assert status == 200
    assert "proj" in body
    assert "/project/proj" in body  # global project navigation
    assert "<meta http-equiv='refresh'" not in body  # no auto-reload jump
    csp = headers["Content-Security-Policy"]
    assert csp.startswith("default-src 'self'")
    assert "style-src 'self' 'unsafe-inline'" in csp
    assert "script-src 'none'" in csp
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_index_lists_pr_reports_and_links(dashboard):
    base, _ = dashboard
    status, _, body = _get(base, "/")
    assert status == 200
    assert "/pr/o/r/1" in body
    assert "pull request reports" in body


def test_project_page_links_to_pr(dashboard):
    base, _ = dashboard
    status, _, body = _get(base, "/project/proj")
    assert status == 200
    assert "/pr/o/r/1" in body


def test_api_projects(dashboard):
    base, _ = dashboard
    status, _, body = _get(base, "/api/projects")
    assert status == 200
    data = json.loads(body)
    assert data[0]["project_key"] == "proj"


def test_project_page_with_trend(dashboard):
    base, _ = dashboard
    status, _, body = _get(base, "/project/proj")
    assert status == 200
    assert "new coverage trend" in body
    assert "84.0" in body
    assert "unresolved issues" in body
    assert "<details" in body  # issues grouped by file, collapsible
    assert "const unused = compute()" in body
    assert "by severity" in body and "by type" in body
    assert "code smells" in body  # KPI tiles from facets


def test_pr_page_lists_issues_with_code(dashboard):
    base, _ = dashboard
    status, _, body = _get(base, "/pr/o/r/1")
    assert status == 200
    assert "python:S1" in body
    assert "pass" in body
    assert "db.execute(payload[&#x27;sql&#x27;])" in body
    assert "class='hit'" in body


def test_unknown_routes_404(dashboard):
    base, _ = dashboard
    status, _, _ = _get(base, "/nope")
    assert status == 404
    status, _, _ = _get(base, "/api/pr/o/r/abc")
    assert status == 400


def test_healthz(dashboard):
    base, _ = dashboard
    status, _, body = _get(base, "/healthz")
    assert status == 200
    assert body == "ok"
