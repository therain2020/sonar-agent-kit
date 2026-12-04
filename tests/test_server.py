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
    assert "class='issues'" in body  # issues rendered as a table
    assert "/project/proj/file/src/p.ts" in body  # drilldown link
    assert "by severity" in body and "by type" in body
    assert "code smells" in body  # KPI tiles from facets


def test_semantics_breadcrumbs_and_sorting(dashboard):
    base, _ = dashboard
    _, _, body = _get(base, "/project/proj")
    assert "<main>" in body
    assert "aria-label='Breadcrumb'" in body
    assert "scope='col'" in body
    assert "<caption" in body
    assert "?sort=" in body  # sortable headers
    assert "<time datetime=" in body  # relative timestamps
    _, _, pr_body = _get(base, "/pr/o/r/1")
    assert "aria-label='Breadcrumb'" in pr_body


def test_table_columns_and_chart_order(dashboard):
    base, _ = dashboard
    _, _, body = _get(base, "/project/proj")
    assert "<colgroup>" in body  # fixed column widths, header stays aligned
    assert "table-layout" in body
    # statistics and charts sit above the issue table
    assert body.index("issues by severity") < body.index("class='issues'")
    assert body.index("unresolved issue trend") < body.index("class='issues'")


def test_file_page_shows_code(dashboard):
    base, _ = dashboard
    status, _, body = _get(base, "/project/proj/file/src/p.ts")
    assert status == 200
    assert "const unused = compute()" in body
    assert "class='hit'" in body


def test_pr_page_lists_issues_with_code(dashboard):
    base, _ = dashboard
    status, _, body = _get(base, "/pr/o/r/1")
    assert status == 200
    assert "python:S1" in body
    assert "pass" in body
    assert "class='issues'" in body
    # the code snippet lives on the per-file drilldown page (snapshot-scoped)
    status, _, file_body = _get(base, "/project/proj/file/src/a.py?snap=1")
    assert status == 200
    assert "db.execute(payload[&#x27;sql&#x27;])" in file_body
    assert "class='hit'" in file_body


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


def _start_server():
    httpd = create_server(0, config.history_path())
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def _bulk_snapshot(total, gate="ERROR"):
    items = [
        {
            "key": f"k{index}",
            "rule": "python:S1",
            "severity": "CRITICAL" if index % 2 else "MINOR",
            "type": "BUG" if index % 2 else "CODE_SMELL",
            "component": f"src/f{index % 5}.py",
            "line": index,
            "message": f"msg {index}",
        }
        for index in range(1, total + 1)
    ]
    return {
        "generated_at": "2026-12-04T10:00:00Z",
        "host": "https://sonar.internal",
        "project_key": "big",
        "branch": "main",
        "gate": {"status": gate, "conditions": []},
        "measures": {},
        "unresolved_issues": total,
        "by_type": {"BUG": (total + 1) // 2, "CODE_SMELL": total // 2},
        "items": items,
        "stats": {
            "total": total,
            "by_type": {"BUG": (total + 1) // 2, "CODE_SMELL": total // 2},
            "by_severity": {"CRITICAL": (total + 1) // 2, "MINOR": total // 2},
        },
        "degraded": False,
    }


def test_pagination_filters_and_delta(sak_env):
    with HistoryStore() as store:
        store.record_project(_bulk_snapshot(40))  # older snapshot
        store.record_project(_bulk_snapshot(30))  # latest snapshot
    httpd, base = _start_server()
    try:
        status, _, body = _get(base, "/project/big")
        assert status == 200
        assert "unresolved issues" in body
        assert "of 30" in body
        assert "-10 vs previous snapshot" in body

        _, _, page_two = _get(base, "/project/big?page=2")
        assert "of 30" in page_two
        assert "prev" in page_two

        _, _, filtered = _get(base, "/project/big?sev=CRITICAL")
        assert "of 15" in filtered
        assert ">all</a>" in filtered  # reset link for the active severity

        _, _, kept = _get(base, "/project/big?sort=line&dir=desc&type=BUG")
        assert kept.count(">all</a>") == 2  # severity + type reset links
        assert "dir=desc" in kept  # filter links preserve the sort state

        _, _, searched = _get(base, "/project/big?q=f1.py")
        assert "of 6" in searched
    finally:
        httpd.shutdown()
        httpd.server_close()
