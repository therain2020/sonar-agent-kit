"""Local read-only dashboard, bound to the loopback interface only.

Pages are server-rendered with inline CSS and inline SVG charts: no external
CDN, no JavaScript, no outbound requests. Data comes exclusively from the
local history database written by ``sak report`` / ``sak project``.
"""

from __future__ import annotations

import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from . import __version__
from .history import HistoryStore

CSP = "default-src 'self'; base-uri 'none'; form-action 'none'"
REFRESH_SECONDS = 30
LOOPBACK_HOSTS = ("127.0.0.1", "localhost")

_STYLE = """
body { font-family: Consolas, 'Courier New', monospace; margin: 24px;
       background: #fafafa; color: #1f2328; }
h1 { font-size: 18px; } h2 { font-size: 15px; margin-top: 24px; }
table { border-collapse: collapse; font-size: 13px; }
th, td { border-bottom: 1px solid #d0d7de; padding: 4px 12px; text-align: left; }
th { background: #f0f3f6; }
.ok { color: #1a7f37; } .bad { color: #cf222e; } .warn { color: #9a6700; }
.muted { color: #656d76; }
code { background: #f0f3f6; padding: 1px 4px; }
.issue { margin: 14px 0; }
pre { background: #fff; border: 1px solid #d0d7de; padding: 8px;
      font-size: 12px; overflow-x: auto; }
pre span { display: block; white-space: pre; }
.hit { background: #fff8c5; }
"""


def create_server(
    port: int, store_path: str | Path, host: str = "127.0.0.1"
) -> ThreadingHTTPServer:
    if host not in LOOPBACK_HOSTS:
        raise ValueError("dashboard only binds to the loopback interface")
    server = ThreadingHTTPServer((host, port), _make_handler(Path(store_path)))
    server.daemon_threads = True
    return server


def serve(port: int, store_path: str | Path) -> int:
    httpd = create_server(port, store_path)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


def _make_handler(store_path: Path) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = f"sak-dashboard/{__version__}"

        def do_GET(self) -> None:
            segments = [
                unquote(part) for part in urlsplit(self.path).path.strip("/").split("/") if part
            ]
            try:
                status, content_type, body = _route(store_path, segments)
            except Exception as exc:  # keep the dashboard alive on bad data
                status, content_type, body = (
                    500,
                    "text/plain; charset=utf-8",
                    f"error: {exc}".encode(),
                )
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    return Handler


def _route(store_path: Path, segments: list[str]) -> tuple[int, str, bytes]:
    if not segments:
        with HistoryStore(store_path) as store:
            return 200, "text/html; charset=utf-8", _index_page(store).encode()
    head, rest = segments[0], segments[1:]
    if head == "healthz":
        return 200, "text/plain; charset=utf-8", b"ok"
    if head == "api":
        return _route_api(store_path, rest)
    if head == "project" and len(rest) == 1:
        with HistoryStore(store_path) as store:
            return 200, "text/html; charset=utf-8", _project_page(store, rest[0]).encode()
    if head == "pr" and len(rest) == 3:
        repo = f"{rest[0]}/{rest[1]}"
        try:
            number = int(rest[2])
        except ValueError:
            return 400, "text/plain; charset=utf-8", b"bad pull request number"
        with HistoryStore(store_path) as store:
            return 200, "text/html; charset=utf-8", _pr_page(store, repo, number).encode()
    return 404, "text/plain; charset=utf-8", b"not found"


def _route_api(store_path: Path, segments: list[str]) -> tuple[int, str, bytes]:
    with HistoryStore(store_path) as store:
        if segments == ["projects"]:
            payload: Any = store.projects()
        elif len(segments) == 2 and segments[0] == "project":
            payload = {
                "project_key": segments[1],
                "latest": store.latest(segments[1]),
                "history": store.history(segments[1]),
            }
        elif len(segments) == 4 and segments[0] == "pr":
            repo = f"{segments[1]}/{segments[2]}"
            try:
                number = int(segments[3])
            except ValueError:
                return 400, "text/plain; charset=utf-8", b"bad pull request number"
            payload = store.latest_pr(repo, number) or {}
        else:
            return 404, "text/plain; charset=utf-8", b"not found"
    return 200, "application/json; charset=utf-8", json.dumps(payload, indent=2).encode()


# -- rendering ----------------------------------------------------------


def _layout(title: str, body: str) -> str:
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<meta http-equiv='refresh' content='{REFRESH_SECONDS}'>"
        f"<title>{html.escape(title)}</title><style>{_STYLE}</style></head>"
        f"<body><h1>{html.escape(title)}</h1>{body}"
        f"<p class='muted'>sak {__version__} - read-only dashboard on 127.0.0.1; "
        "run <code>sak report</code> or <code>sak project</code> to refresh data.</p>"
        "</body></html>"
    )


def _badge(status: str | None) -> str:
    if status == "OK":
        return "<span class='ok'>OK</span>"
    if status == "ERROR":
        return "<span class='bad'>ERROR</span>"
    if status == "NONE":
        return "<span class='warn'>NONE</span>"
    return f"<span class='muted'>{html.escape(status or '-')}</span>"


def _index_page(store: HistoryStore) -> str:
    projects = store.projects()
    if not projects:
        body = (
            "<p>No snapshots yet. Run "
            "<code>sak project &lt;key&gt;</code> or "
            "<code>sak report --repo owner/name --pr N</code> to populate the dashboard.</p>"
        )
        return _layout("sak dashboard", body)
    rows = "".join(
        "<tr><td><a href='/project/{key}'>{key}</a></td><td>{branch}</td>"
        "<td>{gate}</td><td>{issues}</td><td>{verdict}</td><td>{when}</td></tr>".format(
            key=html.escape(project["project_key"]),
            branch=html.escape(project.get("branch") or "-"),
            gate=_badge(project.get("gate_status")),
            issues=project.get("issues_total") or 0,
            verdict=html.escape(project.get("verdict") or "-"),
            when=html.escape(project.get("created_at") or ""),
        )
        for project in projects
    )
    body = (
        "<table><tr><th>project</th><th>branch</th><th>gate</th>"
        "<th>unresolved</th><th>verdict</th><th>updated</th></tr>"
        f"{rows}</table>"
    )
    return _layout("sak dashboard", body)


def _project_page(store: HistoryStore, project_key: str) -> str:
    latest = store.latest(project_key)
    if latest is None:
        return _layout(
            f"project {project_key}",
            "<p>No snapshots for this project yet. Run "
            f"<code>sak project {html.escape(project_key)}</code>.</p>",
        )
    measures = json.loads(latest.get("measures_json") or "{}")
    by_type = json.loads(latest.get("by_type_json") or "{}")
    history = store.history(project_key)
    coverage_points = []
    issue_points = []
    for snapshot in history:
        try:
            value = json.loads(snapshot.get("measures_json") or "{}").get("new_coverage")
        except (TypeError, ValueError):
            value = None
        if value is not None:
            try:
                coverage_points.append(float(value))
            except ValueError:
                pass
        issue_points.append(float(snapshot.get("issues_total") or 0))

    def rows() -> str:
        return "".join(
            "<tr><td>{when}</td><td>{branch}</td><td>{gate}</td>"
            "<td>{issues}</td><td>{degraded}</td></tr>".format(
                when=html.escape(snapshot.get("created_at") or ""),
                branch=html.escape(snapshot.get("branch") or "-"),
                gate=_badge(snapshot.get("gate_status")),
                issues=snapshot.get("issues_total") or 0,
                degraded="yes" if snapshot.get("degraded") else "no",
            )
            for snapshot in reversed(history)
        )

    measure_list = "".join(
        f"<li>{html.escape(str(name))} = {html.escape(str(value))}</li>"
        for name, value in measures.items()
    )
    type_list = "".join(
        f"<li>{html.escape(str(kind))} = {count}</li>" for kind, count in by_type.items()
    )
    body = (
        f"<p>gate: {_badge(latest.get('gate_status'))} &nbsp; "
        f"unresolved: {latest.get('issues_total') or 0} &nbsp; "
        f"updated: {html.escape(latest.get('created_at') or '')}</p>"
        f"<h2>new coverage trend</h2>{_trend_svg(coverage_points, 'new coverage %')}"
        f"<h2>unresolved issue trend</h2>{_trend_svg(issue_points, 'issues')}"
        f"<h2>latest measures</h2><ul>{measure_list or '<li>none</li>'}</ul>"
        f"<h2>latest issue types</h2><ul>{type_list or '<li>none</li>'}</ul>"
        "<h2>snapshots</h2><table><tr><th>time</th><th>branch</th><th>gate</th>"
        f"<th>issues</th><th>degraded</th></tr>{rows()}</table>"
        "<p class='muted'><a href='/'>back to overview</a></p>"
    )
    return _layout(f"project {project_key}", body)


def _pr_page(store: HistoryStore, repo: str, number: int) -> str:
    snapshot = store.latest_pr(repo, number)
    if snapshot is None:
        return _layout(
            f"{repo} #{number}",
            "<p>No report recorded for this pull request yet. Run "
            f"<code>sak report --repo {html.escape(repo)} --pr {number}</code>.</p>",
        )
    blocks = "".join(_issue_block(issue) for issue in snapshot["issues"])
    body = (
        f"<p>verdict: {html.escape(snapshot.get('verdict') or '-')} &nbsp; "
        f"gate: {_badge(snapshot.get('gate_status'))} &nbsp; "
        f"issues: {snapshot.get('issues_total') or 0} &nbsp; "
        f"recorded: {html.escape(snapshot.get('created_at') or '')}</p>"
        f"<h2>issues</h2>{blocks or '<p class=muted>no issues recorded</p>'}"
        "<p class='muted'><a href='/'>back to overview</a></p>"
    )
    return _layout(f"{repo} #{number}", body)


def _issue_block(issue: dict[str, Any]) -> str:
    location = issue.get("component") or ""
    if issue.get("line"):
        location += f":{issue['line']}"
    header = (
        f"<p>[{html.escape(issue.get('severity') or '')}/"
        f"{html.escape(issue.get('type') or '')}] {html.escape(location)} "
        f"<code>{html.escape(issue.get('rule') or '')}</code> "
        f"{html.escape(issue.get('message') or '')}</p>"
    )
    return f"<div class='issue'>{header}{_snippet_html(issue.get('snippet_json'))}</div>"


def _snippet_html(raw: Any) -> str:
    if not raw:
        return ""
    try:
        snippet = json.loads(raw)
    except (TypeError, ValueError):
        return ""
    if not isinstance(snippet, dict):
        return ""
    highlighted = snippet.get("line")
    rows = []
    for entry in snippet.get("lines") or []:
        code = html.escape(str(entry.get("code") or "")) or "&nbsp;"
        number = entry.get("line")
        prefix = f"{str(number):>5} | "
        attr = " class='hit'" if number == highlighted else ""
        rows.append(f"<span{attr}>{prefix}{code}</span>")
    return "<pre>" + "\n".join(rows) + "</pre>"


def _trend_svg(values: list[float], label: str, width: int = 360, height: int = 90) -> str:
    if len(values) < 2:
        return f"<p class='muted'>not enough snapshots for a {html.escape(label)} trend</p>"
    low, high = min(values), max(values)
    span = (high - low) or 1.0
    step = (width - 20) / (len(values) - 1)
    points = " ".join(
        f"{10 + index * step:.1f},{10 + (height - 20) * (1 - (value - low) / span):.1f}"
        for index, value in enumerate(values)
    )
    return (
        f"<svg viewBox='0 0 {width} {height}' width='{width}' height='{height}' "
        "role='img' aria-hidden='true'>"
        f"<rect width='{width}' height='{height}' fill='#fff' stroke='#d0d7de'/>"
        f"<polyline fill='none' stroke='#2563eb' stroke-width='2' points='{points}'/>"
        "</svg>"
        f"<p class='muted'>{html.escape(label)}: {low:g} .. {high:g} over {len(values)} snapshots</p>"
    )
