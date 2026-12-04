"""Local read-only dashboard, bound to the loopback interface only.

Pages are server-rendered with inline CSS and inline SVG charts: no external
CDN, no JavaScript, no outbound requests. Data comes exclusively from the
local history database written by ``sak report`` / ``sak project``.

Visual language follows the Google Antigravity site tokens: near-black grey
surfaces, #3279f9 blue accent, pill-shaped controls, mono labels.
"""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from . import __version__
from .history import HistoryStore

CSP = (
    "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'none'; "
    "img-src 'self' data:; base-uri 'none'; form-action 'none'"
)
LOOPBACK_HOSTS = ("127.0.0.1", "localhost")
SEVERITY_ORDER = ("BLOCKER", "CRITICAL", "MAJOR", "MINOR", "INFO")
SEVERITY_COLORS = {
    "BLOCKER": "#ff8a80",
    "CRITICAL": "#ffab91",
    "MAJOR": "#fdd663",
    "MINOR": "#8ab4f8",
    "INFO": "#9aa0a6",
}
TYPE_COLORS = {
    "BUG": "#f28b82",
    "VULNERABILITY": "#fdd663",
    "CODE_SMELL": "#8ab4f8",
    "SECURITY_HOTSPOT": "#c58af9",
}
TYPE_LABELS = {
    "BUG": "Bugs",
    "VULNERABILITY": "Vulnerabilities",
    "CODE_SMELL": "Code smells",
    "SECURITY_HOTSPOT": "Hotspots",
}

_STYLE = """
:root {
  color-scheme: dark;
  --bg: #0a0b0e;
  --surface: #121317;
  --surface-high: #18191d;
  --line: rgba(255, 255, 255, .08);
  --line-soft: rgba(255, 255, 255, .05);
  --text: #e8eaed;
  --muted: #9aa0a6;
  --dim: #6b7280;
  --blue: #3279f9;
  --blue-soft: #8ab4f8;
  --ok: #81c995;
  --bad: #f28b82;
  --warn: #fdd663;
  --sans: "Segoe UI Variable Text", "Segoe UI", system-ui, -apple-system, sans-serif;
  --mono: "Cascadia Code", Consolas, ui-monospace, SFMono-Regular, Menlo, monospace;
  --radius: 18px;
  --pill: 999px;
}
* { box-sizing: border-box; }
* { scrollbar-width: thin; scrollbar-color: rgba(255, 255, 255, .18) transparent; }
::-webkit-scrollbar { width: 10px; height: 10px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb {
  background: rgba(255, 255, 255, .14); border-radius: 8px;
  border: 2px solid transparent; background-clip: content-box;
}
::-webkit-scrollbar-thumb:hover { background: rgba(255, 255, 255, .26); background-clip: content-box; }
::-webkit-scrollbar-corner { background: transparent; }
html { background: var(--bg); }
body {
  margin: 0;
  color: var(--text);
  font: 15px/1.55 var(--sans);
  background-color: var(--bg);
  background-image:
    radial-gradient(1100px 480px at 12% -12%, rgba(50, 121, 249, .16), transparent 62%),
    radial-gradient(900px 420px at 92% -6%, rgba(138, 180, 248, .07), transparent 60%);
  background-repeat: no-repeat;
  -webkit-font-smoothing: antialiased;
}
.wrap { max-width: 1140px; margin: 0 auto; padding: 0 32px 56px; }
a { color: var(--blue-soft); text-decoration: none; }
a:hover { color: #fff; }
header.top {
  position: sticky; top: 0; z-index: 10;
  display: flex; align-items: center; justify-content: space-between; gap: 20px;
  padding: 16px 0; border-bottom: 1px solid var(--line);
  background: rgba(10, 11, 14, .86); backdrop-filter: blur(12px);
}
nav { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.brand { font-size: 21px; font-weight: 600; letter-spacing: -.02em; }
.brand em { font-style: normal; color: var(--blue-soft); }
.brand small {
  display: block; font: 10.5px/1 var(--mono); letter-spacing: .18em;
  text-transform: uppercase; color: var(--dim); margin-top: 5px;
}
nav .pill { margin-left: 8px; }
.eyebrow {
  font: 11px/1.2 var(--mono); letter-spacing: .16em; text-transform: uppercase;
  color: var(--muted);
}
h1.display {
  font-size: clamp(26px, 3.2vw, 38px); font-weight: 380; letter-spacing: -.03em;
  line-height: 1.12; margin: 16px 0 8px;
}
.lede { color: var(--muted); max-width: 660px; margin: 0 0 8px; }
.card {
  background: linear-gradient(180deg, rgba(255, 255, 255, .035), rgba(255, 255, 255, .012));
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 22px 24px;
}
.grid { display: grid; gap: 16px; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); margin: 26px 0; }
.grid.two { grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); }
h2 {
  font: 11px/1.2 var(--mono); letter-spacing: .16em; text-transform: uppercase;
  color: var(--muted); margin: 34px 0 12px;
}
h2.first { margin-top: 26px; }
.stat .value {
  font-size: 38px; font-weight: 300; letter-spacing: -.03em; line-height: 1.1;
  font-variant-numeric: tabular-nums;
}
.stat .value small { font-size: 15px; color: var(--muted); letter-spacing: 0; }
.stat .label { margin-top: 6px; }
.kpi { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 14px; margin: 24px 0; }
.kpi .card { padding: 18px 20px; }
.kpi .num {
  font-size: 34px; font-weight: 300; letter-spacing: -.03em; line-height: 1.05;
  font-variant-numeric: tabular-nums;
}
.kpi .unit { font-size: 13px; color: var(--muted); margin-left: 6px; }
.dist-bar {
  display: flex; height: 10px; border-radius: 999px; overflow: hidden;
  background: rgba(255, 255, 255, .06); margin-top: 12px;
}
.dist-bar span { display: block; height: 100%; }
.legend {
  display: flex; flex-wrap: wrap; gap: 6px 18px; list-style: none;
  margin: 12px 0 0; padding: 0; font: 12px var(--mono); color: var(--muted);
}
.legend i { display: inline-block; width: 8px; height: 8px; border-radius: 2px; margin-right: 6px; }
.legend b { color: var(--text); font-weight: 500; }
.delta { font: 11.5px var(--mono); margin-top: 6px; }
.delta.up { color: var(--bad); } .delta.down { color: var(--ok); } .delta.flat { color: var(--muted); }
.filters {
  display: flex; flex-wrap: wrap; align-items: center; gap: 10px 8px;
  padding: 12px 14px; border-bottom: 1px solid var(--line-soft);
}
.filters form { display: flex; gap: 8px; flex: 1 1 320px; }
.filters .group {
  display: flex; flex-wrap: wrap; align-items: center; gap: 6px;
}
.filters .group-label {
  font: 10.5px var(--mono); letter-spacing: .12em; text-transform: uppercase;
  color: var(--dim); margin-right: 2px;
}
.filters input[type=text] {
  background: #0d0f13; border: 1px solid var(--line); border-radius: 10px;
  color: var(--text); font: 13px var(--mono); padding: 7px 12px; min-width: 260px;
}
.filters button {
  background: rgba(50, 121, 249, .16); border: 1px solid rgba(50, 121, 249, .4);
  color: #fff; border-radius: 10px; font: 500 12.5px var(--sans);
  padding: 7px 14px; cursor: pointer;
}
.filters .spacer, .pager .spacer { flex: 1; }
.filters a.filter { font: 12px var(--mono); color: var(--muted); padding: 4px 8px; border-radius: 8px; }
.filters a.filter:hover { background: rgba(255, 255, 255, .06); color: #fff; }
.filters a.filter.active { background: rgba(50, 121, 249, .16); color: #fff; }
table.issues {
  width: 100%; min-width: 860px;
  table-layout: fixed;
  border-collapse: separate;
  border-spacing: 0;
}
table.issues th { white-space: nowrap; padding: 9px 12px; }
table.issues td { vertical-align: middle; padding: 9px 12px; }
table.issues .pill { padding: 1px 8px; font-size: 10.5px; }
td.trunc { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--muted); }
.pathcell { display: flex; min-width: 0; }
.pathcell .path { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pathcell .line { color: var(--dim); white-space: nowrap; font-family: var(--mono); font-size: 12.5px; }
.pager {
  display: flex; align-items: center; gap: 14px;
  padding: 12px 14px; border-top: 1px solid var(--line-soft);
  font: 12px var(--mono); color: var(--muted);
}
.pager a { padding: 3px 10px; border-radius: 8px; border: 1px solid var(--line); }
.pager a:hover { background: rgba(255, 255, 255, .06); }
.pager .off { opacity: .35; }
main { display: block; }
:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }
.sr-only {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0;
}
.crumbs {
  display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
  font: 12px var(--mono); color: var(--muted); margin: 20px 0 0;
}
.crumbs a { color: var(--muted); }
.crumbs a:hover { color: #fff; }
.crumbs .sep { color: var(--dim); }
.tablewrap { overflow-x: auto; }
th a { color: var(--muted); }
th a:hover { color: #fff; }
th .arrow { color: var(--blue-soft); margin-left: 4px; }
th.num, td.num { text-align: right; }
.pager .current {
  padding: 3px 10px; border-radius: 8px;
  background: rgba(50, 121, 249, .16); border: 1px solid rgba(50, 121, 249, .4);
  color: #fff;
}
.notice {
  font: 12px/1.7 var(--mono); color: var(--muted);
  border-left: 2px solid var(--blue); padding-left: 12px; margin: 14px 0;
}
@media print {
  html, body { background: #fff !important; color: #111 !important; }
  header.top, nav, .filters, .pager, footer { display: none !important; }
  .card, details, table, pre.code { border-color: #d0d7de !important; background: #fff !important; }
  a { color: #111 !important; }
}
.pill {
  display: inline-flex; align-items: center; gap: 6px; padding: 3px 11px;
  border-radius: var(--pill); border: 1px solid transparent;
  font: 500 12px/1.5 var(--sans);
}
.pill.ok { color: var(--ok); background: rgba(129, 201, 149, .12); border-color: rgba(129, 201, 149, .28); }
.pill.bad { color: var(--bad); background: rgba(242, 139, 130, .12); border-color: rgba(242, 139, 130, .28); }
.pill.warn { color: var(--warn); background: rgba(253, 214, 99, .10); border-color: rgba(253, 214, 99, .26); }
.pill.neutral { color: var(--muted); background: rgba(255, 255, 255, .05); border-color: var(--line); }
.pill.nav { color: var(--text); background: rgba(255, 255, 255, .04); border-color: var(--line); }
.pill.nav:hover { background: rgba(255, 255, 255, .09); color: #fff; }
.pill.nav.active { background: rgba(50, 121, 249, .16); border-color: rgba(50, 121, 249, .4); color: #fff; }
.pill.sev { font-family: var(--mono); font-size: 11px; letter-spacing: .04em; padding: 2px 9px; }
.sev-BLOCKER { color: #ff8a80; background: rgba(255, 138, 128, .14); border-color: rgba(255, 138, 128, .35); }
.sev-CRITICAL { color: #ffab91; background: rgba(255, 171, 145, .12); border-color: rgba(255, 171, 145, .3); }
.sev-MAJOR { color: var(--warn); background: rgba(253, 214, 99, .10); border-color: rgba(253, 214, 99, .26); }
.sev-MINOR { color: var(--blue-soft); background: rgba(138, 180, 248, .10); border-color: rgba(138, 180, 248, .24); }
.sev-INFO { color: var(--muted); background: rgba(255, 255, 255, .05); border-color: var(--line); }
table { width: 100%; border-collapse: collapse; }
th {
  text-align: left; font: 11px/1.2 var(--mono); letter-spacing: .14em;
  text-transform: uppercase; color: var(--muted); font-weight: 500;
  padding: 10px 12px; border-bottom: 1px solid var(--line);
}
td { padding: 12px; border-bottom: 1px solid var(--line-soft); font-variant-numeric: tabular-nums; }
tbody tr:hover td { background: rgba(255, 255, 255, .022); }
td.num { text-align: right; }
.mono { font-family: var(--mono); font-size: 12.5px; }
.muted { color: var(--muted); }
.dim { color: var(--dim); }
.chips { display: flex; flex-wrap: wrap; gap: 8px; }
.chip {
  font: 12px/1.5 var(--mono); color: var(--text); background: rgba(255, 255, 255, .04);
  border: 1px solid var(--line); border-radius: 10px; padding: 4px 10px;
}
.issue { padding: 14px 0; border-bottom: 1px solid var(--line-soft); }
.issue:last-child { border-bottom: none; }
.issue p { margin: 0; }
.issue .where { font-family: var(--mono); font-size: 13px; color: var(--text); }
.issue .meta { margin-top: 4px; color: var(--muted); font-size: 13.5px; }
.issue .head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
pre.code {
  background: #0d0f13; border: 1px solid var(--line); border-radius: 12px;
  padding: 10px 0; overflow-x: auto; margin: 10px 0 0;
  font: 13px/1.7 var(--mono);
}
pre.code span { display: block; padding: 0 16px; white-space: pre; color: #c9d1d9; }
pre.code span.hit {
  background: rgba(50, 121, 249, .14);
  box-shadow: inset 2px 0 0 var(--blue-soft);
  color: #fff;
}
svg.trend { width: 100%; height: auto; display: block; }
.trend-note { margin: 8px 0 0; }
footer {
  margin-top: 48px; padding-top: 18px; border-top: 1px solid var(--line);
  color: var(--dim); font: 11.5px/1.7 var(--mono);
}
footer code { color: var(--muted); }
.empty { padding: 34px 0; color: var(--muted); }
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
            parts = urlsplit(self.path)
            segments = [unquote(part) for part in parts.path.strip("/").split("/") if part]
            query = {key: value[0] for key, value in parse_qs(parts.query).items()}
            try:
                status, content_type, body = _route(store_path, segments, query)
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


def _route(
    store_path: Path, segments: list[str], query: dict[str, str]
) -> tuple[int, str, bytes]:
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
            page = _project_page(store, rest[0], query)
        return 200, "text/html; charset=utf-8", page.encode()
    if head == "project" and len(rest) >= 3 and rest[1] == "file":
        component = "/".join(rest[2:])
        with HistoryStore(store_path) as store:
            page = _file_page(store, rest[0], component, query)
        return 200, "text/html; charset=utf-8", page.encode()
    if head == "pr" and len(rest) == 3:
        repo = f"{rest[0]}/{rest[1]}"
        try:
            number = int(rest[2])
        except ValueError:
            return 400, "text/plain; charset=utf-8", b"bad pull request number"
        with HistoryStore(store_path) as store:
            page = _pr_page(store, repo, number, query)
        return 200, "text/html; charset=utf-8", page.encode()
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


# -- layout -------------------------------------------------------------


def _layout(
    title: str, body: str, nav: str = "", updated: str = "", crumbs: str = ""
) -> str:
    stamp = f" &middot; snapshot {html.escape(updated)}" if updated else ""
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{html.escape(title)} - sak</title><style>{_STYLE}</style></head>"
        "<body><div class='wrap'>"
        "<header class='top'>"
        "<div class='brand'>sak<em>.</em>"
        "<small>sonar agent kit &middot; read-only dashboard</small></div>"
        f"<nav>{nav}</nav>"
        "</header>"
        f"<main>{crumbs}{body}</main>"
        f"<footer>sak {__version__} &middot; 127.0.0.1 only{stamp}"
        " &middot; populate with <code>sak report</code> / <code>sak project</code>"
        "</footer>"
        "</div></body></html>"
    )


def _crumbs(items: list[tuple[str, str | None]]) -> str:
    parts = []
    for index, (label, href) in enumerate(items):
        if index:
            parts.append("<span class='sep'>/</span>")
        if href:
            parts.append(f"<a href='{html.escape(href)}'>{html.escape(label)}</a>")
        else:
            parts.append(f"<span>{html.escape(label)}</span>")
    return f"<nav class='crumbs' aria-label='Breadcrumb'>{''.join(parts)}</nav>"


def _rel_time(value: str | None) -> str:
    if not value:
        return ""
    try:
        moment = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return html.escape(value)
    seconds = int((datetime.now(timezone.utc) - moment).total_seconds())
    if seconds < 60:
        label = "just now"
    elif seconds < 3600:
        label = f"{seconds // 60}m ago"
    elif seconds < 86400:
        label = f"{seconds // 3600}h ago"
    elif seconds < 86400 * 30:
        label = f"{seconds // 86400}d ago"
    else:
        label = moment.strftime("%Y-%m-%d")
    return f"<time datetime='{html.escape(value)}' title='{html.escape(value)}'>{label}</time>"


def _nav(store: HistoryStore, current: str | None = None) -> str:
    parts = ["<a class='pill nav' href='/'>overview</a>"]
    for project in store.projects()[:8]:
        key = project["project_key"]
        short = key.split(":")[-1]
        active = " active" if key == current else ""
        parts.append(
            f"<a class='pill nav{active}' href='/project/{quote(key)}' "
            f"title='{html.escape(key)}'>{html.escape(short)}</a>"
        )
    return "".join(parts)


def _pill(status: str | None) -> str:
    if status == "OK":
        return "<span class='pill ok'>OK</span>"
    if status == "ERROR":
        return "<span class='pill bad'>ERROR</span>"
    if status == "NONE":
        return "<span class='pill warn'>NONE</span>"
    if not status:
        return "<span class='pill neutral'>&mdash;</span>"
    return f"<span class='pill neutral'>{html.escape(status)}</span>"


def _verdict_pill(verdict: str | None) -> str:
    css = {"pass": "ok", "fail": "bad"}.get(verdict or "", "neutral")
    return f"<span class='pill {css}'>{html.escape(verdict or '—')}</span>"


def _index_page(store: HistoryStore) -> str:
    projects = store.projects()
    hero = (
        "<p class='eyebrow'>sonarqube &middot; github ci &middot; local</p>"
        "<h1 class='display'>Quality gates,<br>in one glance.</h1>"
        "<p class='lede'>Every snapshot your agents and teammates pulled, collected "
        "from the local history database. Nothing leaves this machine.</p>"
    )
    nav = _nav(store)
    if not projects:
        body = hero + (
            "<div class='card empty'>No snapshots yet. Run "
            "<span class='mono'>sak project &lt;key&gt;</span> or "
            "<span class='mono'>sak report --repo owner/name --pr N</span> "
            "to populate the dashboard.</div>"
        )
        return _layout("overview", body, nav=nav)

    failing = sum(1 for project in projects if project.get("gate_status") == "ERROR")
    portfolio = {"total": 0, "by_type": {}, "by_severity": {}}
    for project in projects:
        row = store.latest(project["project_key"])
        if not row:
            continue
        snapshot_stats = json.loads(row.get("stats_json") or "{}")
        portfolio["total"] += int(
            snapshot_stats.get("total") or row.get("issues_total") or 0
        )
        for field in ("by_type", "by_severity"):
            for name, count in (snapshot_stats.get(field) or {}).items():
                bucket = portfolio[field]
                bucket[str(name)] = bucket.get(str(name), 0) + int(count or 0)
    stats = (
        "<div class='kpi'>"
        + _kpi(portfolio["total"], "unresolved across projects")
        + _kpi(portfolio["by_type"].get("BUG", 0), "bugs")
        + _kpi(portfolio["by_type"].get("VULNERABILITY", 0), "vulnerabilities")
        + _kpi(portfolio["by_type"].get("CODE_SMELL", 0), "code smells")
        + _kpi(len(projects), f"projects · {failing} gate error")
        + "</div>"
        + "<div class='grid two'>"
        "<div class='card'><h2 class='first'>by severity</h2>"
        f"{_distribution_html(portfolio['by_severity'], SEVERITY_COLORS)}</div>"
        "<div class='card'><h2 class='first'>by type</h2>"
        f"{_distribution_html(portfolio['by_type'], TYPE_COLORS)}</div>"
        "</div>"
    )
    rows = "".join(
        "<tr><td><a href='/project/{key}'>{key}</a></td>"
        "<td class='mono dim'>{branch}</td><td>{gate}</td>"
        "<td class='num'>{issues}</td><td>{verdict}</td>"
        "<td class='mono dim'>{when}</td></tr>".format(
            key=html.escape(project["project_key"]),
            branch=html.escape(project.get("branch") or "—"),
            gate=_pill(project.get("gate_status")),
            issues=project.get("issues_total") or 0,
            verdict=_verdict_pill(project.get("verdict")),
            when=_rel_time(project.get("created_at")),
        )
        for project in projects
    )
    prs = store.pull_requests()
    if prs:
        pr_rows = "".join(
            "<tr><td><a href='/pr/{repo}/{number}'>#{number}</a></td>"
            "<td class='mono'>{repo}</td><td class='mono dim'>{project}</td>"
            "<td>{gate}</td><td class='num'>{issues}</td><td>{verdict}</td>"
            "<td class='mono dim'>{when}</td></tr>".format(
                repo=html.escape(pr.get("repo") or "—"),
                number=pr.get("pull_request"),
                project=html.escape(pr.get("project_key") or ""),
                gate=_pill(pr.get("gate_status")),
                issues=pr.get("issues_total") or 0,
                verdict=_verdict_pill(pr.get("verdict")),
                when=_rel_time(pr.get("created_at")),
            )
            for pr in prs
        )
        pr_section = (
            "<h2>pull request reports &middot; file, line &amp; code</h2>"
            "<div class='card' style='padding:6px 10px'><div class='tablewrap'><table>"
            "<caption class='sr-only'>Pull request reports</caption>"
            "<thead><tr><th scope='col'>PR</th><th scope='col'>repository</th>"
            "<th scope='col'>project</th><th scope='col'>gate</th>"
            "<th scope='col' style='text-align:right'>issues</th>"
            "<th scope='col'>verdict</th><th scope='col'>recorded</th></tr></thead>"
            f"<tbody>{pr_rows}</tbody></table></div></div>"
        )
    else:
        pr_section = (
            "<h2>pull request reports &middot; file, line &amp; code</h2>"
            "<div class='card empty'>No pull request reports yet. Run "
            "<span class='mono'>sak report --repo owner/name --pr N</span>, "
            "then click the pull request here to open its issues.</div>"
        )
    body = (
        hero
        + stats
        + pr_section
        + "<h2>projects</h2>"
        + "<div class='card' style='padding:6px 10px'><div class='tablewrap'><table>"
        "<caption class='sr-only'>Projects</caption>"
        "<thead><tr><th scope='col'>project</th><th scope='col'>branch</th>"
        "<th scope='col'>gate</th>"
        "<th scope='col' style='text-align:right'>unresolved</th>"
        "<th scope='col'>verdict</th><th scope='col'>updated</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div></div>"
    )
    return _layout("overview", body, nav=nav)


PAGE_SIZE = 25


def _count_attr(issues: list[dict[str, Any]], field: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for issue in issues:
        value = str(issue.get(field) or "").upper()
        if value:
            counts[value] = counts.get(value, 0) + 1
    return counts


def _filter_link(
    base_path: str, params: dict[str, str], label: str, active: bool
) -> str:
    clean = {key: value for key, value in params.items() if value}
    url = base_path + ("?" + urlencode(clean) if clean else "")
    css = " active" if active else ""
    return f"<a class='filter{css}' href='{html.escape(url)}'>{html.escape(label)}</a>"


def _filter_bar(
    issues: list[dict[str, Any]], filters: dict[str, str], base_path: str
) -> str:
    q = filters.get("q") or ""
    sev = (filters.get("sev") or "").upper()
    typ = (filters.get("type") or "").upper()
    keep = {
        key: value
        for key, value in filters.items()
        if value and key in ("sort", "dir")
    }

    def params(**overrides: str) -> dict[str, str]:
        merged = {"q": q, "sev": sev, "type": typ, **keep}
        merged.update(overrides)
        return merged

    parts = ["<div class='filters'>"]
    hidden = "".join(
        f"<input type='hidden' name='{html.escape(key)}' value='{html.escape(value)}'>"
        for key, value in keep.items()
    )
    if sev:
        hidden += f"<input type='hidden' name='sev' value='{html.escape(sev)}'>"
    if typ:
        hidden += f"<input type='hidden' name='type' value='{html.escape(typ)}'>"
    reset = (
        f"<a class='filter' href='{html.escape(base_path)}'>reset</a>"
        if q or sev or typ
        else ""
    )
    parts.append(
        f"<form method='get' action='{html.escape(base_path)}'>"
        f"<input type='text' name='q' value='{html.escape(q)}' "
        "aria-label='Search issues' placeholder='Search file, rule or message'>"
        f"{hidden}<button>Search</button></form>{reset}"
    )
    sev_counts = _count_attr(issues, "severity")
    severity_links = [
        _filter_link(
            base_path,
            params(sev=candidate),
            f"{candidate} {count}",
            active=candidate == sev,
        )
        for candidate in SEVERITY_ORDER
        for count in [sev_counts.get(candidate)]
        if count
    ]
    severity_links.append(
        _filter_link(base_path, params(sev=""), "all", active=not sev)
    )
    parts.append(
        "<span class='group'><span class='group-label'>severity</span>"
        + "".join(severity_links)
        + "</span>"
    )
    type_counts = _count_attr(issues, "type")
    type_links = [
        _filter_link(
            base_path,
            params(type=candidate),
            f"{candidate} {count}",
            active=candidate == typ,
        )
        for candidate, count in sorted(type_counts.items())
    ]
    if typ:
        type_links.append(
            _filter_link(base_path, params(type=""), "all", active=False)
        )
    parts.append(
        "<span class='group'><span class='group-label'>type</span>"
        + "".join(type_links)
        + "</span>"
    )
    parts.append("</div>")
    return "".join(parts)


def _pager(
    total: int,
    page_no: int,
    pages: int,
    base_path: str,
    filters: dict[str, str],
) -> str:
    if total == 0:
        return ""
    start = (page_no - 1) * PAGE_SIZE + 1
    end = min(total, page_no * PAGE_SIZE)

    def link(target: int, label: str, rel: str | None = None) -> str:
        params = {
            key: value
            for key, value in filters.items()
            if value and key not in ("page",)
        }
        params["page"] = str(target)
        url = f"{base_path}?{urlencode(params)}"
        rel_attr = f" rel='{rel}'" if rel else ""
        return f"<a{rel_attr} href='{html.escape(url)}'>{label}</a>"

    if pages <= 7:
        numbers: list[int | None] = list(range(1, pages + 1))
    else:
        keep = sorted({1, pages, page_no - 1, page_no, page_no + 1})
        numbers = []
        last = 0
        for number in keep:
            if number < 1 or number > pages:
                continue
            if number - last > 1:
                numbers.append(None)
            numbers.append(number)
            last = number
    page_links = []
    for number in numbers:
        if number is None:
            page_links.append("<span class='off'>&hellip;</span>")
        elif number == page_no:
            page_links.append(f"<span class='current' aria-current='page'>{number}</span>")
        else:
            page_links.append(link(number, str(number)))
    prev_link = (
        "<span class='off'>prev</span>"
        if page_no <= 1
        else link(page_no - 1, "prev", rel="prev")
    )
    next_link = (
        "<span class='off'>next</span>"
        if page_no >= pages
        else link(page_no + 1, "next", rel="next")
    )
    return (
        f"<div class='pager'><span>Showing {start}&ndash;{end} of {total}</span>"
        "<span class='spacer'></span>"
        f"{prev_link}{''.join(page_links)}{next_link}</div>"
    )


def _issue_row(
    issue: dict[str, Any],
    project_key: str,
    host: str | None,
    snapshot_id: int,
) -> str:
    component = issue.get("component") or ""
    line = issue.get("line")
    if project_key and component:
        file_url = (
            f"/project/{quote(project_key)}/file/{quote(component)}?snap={snapshot_id}"
        )
        file_cell = (
            f"<a class='mono path' title='{html.escape(component)}' "
            f"href='{html.escape(file_url)}'>{html.escape(component)}</a>"
        )
    else:
        file_cell = (
            f"<span class='mono path' title='{html.escape(component)}'>"
            f"{html.escape(component)}</span>"
        )
    if line:
        file_cell += f"<span class='line'>:{line}</span>"
    sonar_cell = ""
    if host and issue.get("key") and project_key:
        sonar_url = (
            f"{host.rstrip('/')}/project/issues?id={quote(project_key)}"
            f"&issues={quote(str(issue['key']))}"
        )
        sonar_cell = (
            f"<a href='{html.escape(sonar_url)}' target='_blank' rel='noreferrer' "
            "title='open in SonarQube'>&#8599;</a>"
        )
    message = html.escape(issue.get("message") or "")
    return (
        "<tr>"
        f"<td>{_severity_pill(issue.get('severity'))}</td>"
        f"<td><span class='pill neutral'>{html.escape(issue.get('type') or '')}</span></td>"
        f"<td><span class='pathcell'>{file_cell}</span></td>"
        f"<td class='mono dim'>{html.escape(issue.get('rule') or '')}</td>"
        f"<td class='trunc' title='{message}'>{message}</td>"
        f"<td class='num'>{sonar_cell}</td>"
        "</tr>"
    )


def _sort_link(
    label: str,
    key: str,
    sort: str,
    direction: str,
    base_path: str,
    filters: dict[str, str],
) -> str:
    active = key == sort
    next_dir = "desc" if active and direction == "asc" else "asc"
    params = {
        name: value
        for name, value in filters.items()
        if value and name not in ("sort", "dir", "page")
    }
    params["sort"] = key
    params["dir"] = next_dir
    url = f"{base_path}?{urlencode(params)}"
    arrow = ""
    if active:
        arrow = "&#8593;" if direction == "asc" else "&#8595;"
        arrow = f"<span class='arrow'>{arrow}</span>"
    return f"<a href='{html.escape(url)}'>{label}{arrow}</a>"


def _sort_th(
    label: str,
    key: str,
    sort: str,
    direction: str,
    base_path: str,
    filters: dict[str, str],
) -> str:
    active = key == sort
    aria = (
        ("ascending" if direction == "asc" else "descending") if active else "none"
    )
    return (
        f"<th scope='col' aria-sort='{aria}'>"
        f"{_sort_link(label, key, sort, direction, base_path, filters)}</th>"
    )


def _issues_section(
    issues: list[dict[str, Any]],
    *,
    project_key: str,
    host: str | None,
    snapshot_id: int,
    base_path: str,
    filters: dict[str, str],
    server_total: int | None = None,
) -> str:
    severity = (filters.get("sev") or "").upper()
    type_filter = (filters.get("type") or "").upper()
    text = (filters.get("q") or "").strip().lower()
    sort = (filters.get("sort") or "severity").lower()
    if sort not in ("severity", "file", "line", "rule"):
        sort = "severity"
    direction = "desc" if (filters.get("dir") or "").lower() == "desc" else "asc"
    try:
        page_no = max(1, int(filters.get("page") or 1))
    except ValueError:
        page_no = 1

    selected = []
    for issue in issues:
        if severity and (issue.get("severity") or "").upper() != severity:
            continue
        if type_filter and (issue.get("type") or "").upper() != type_filter:
            continue
        if text:
            haystack = " ".join(
                str(issue.get(field) or "")
                for field in ("component", "rule", "message")
            ).lower()
            if text not in haystack:
                continue
        selected.append(issue)

    def sort_key(issue: dict[str, Any]) -> Any:
        if sort == "severity":
            value = issue.get("severity") or "INFO"
            return (
                SEVERITY_ORDER.index(value)
                if value in SEVERITY_ORDER
                else len(SEVERITY_ORDER)
            )
        if sort == "file":
            return (issue.get("component") or "", issue.get("line") or 0)
        if sort == "line":
            return issue.get("line") or 0
        return issue.get("rule") or ""

    selected.sort(key=sort_key, reverse=direction == "desc")
    total = len(selected)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page_no = min(page_no, pages)
    start = (page_no - 1) * PAGE_SIZE
    rows = "".join(
        _issue_row(issue, project_key, host, snapshot_id)
        for issue in selected[start : start + PAGE_SIZE]
    )
    note = ""
    if server_total and server_total > len(issues):
        note = (
            f"<p class='notice'>The analysis reports {server_total} issues; "
            f"this snapshot holds {len(issues)} of them.</p>"
        )
    header = (
        "<thead><tr>"
        + _sort_th("severity", "severity", sort, direction, base_path, filters)
        + "<th scope='col'>type</th>"
        + _sort_th("file &middot; line", "file", sort, direction, base_path, filters)
        + _sort_th("rule", "rule", sort, direction, base_path, filters)
        + "<th scope='col'>message</th>"
        + "<th scope='col'><span class='sr-only'>open in SonarQube</span></th>"
        + "</tr></thead>"
    )
    return (
        "<div class='card' style='padding:0'>"
        + _filter_bar(issues, filters, base_path)
        + note
        + "<div class='tablewrap'><table class='issues'>"
        "<caption class='sr-only'>Unresolved issues</caption>"
        "<colgroup>"
        "<col style='width:96px'><col style='width:118px'><col style='width:30%'>"
        "<col style='width:16%'><col><col style='width:40px'>"
        "</colgroup>"
        + header
        + f"<tbody>{rows or '<tr><td colspan=6 class=empty>no issues match these filters</td></tr>'}</tbody></table></div>"
        + _pager(total, page_no, pages, base_path, filters)
        + "</div>"
    )


def _project_page(
    store: HistoryStore, project_key: str, query: dict[str, str] | None = None
) -> str:
    query = query or {}
    nav = _nav(store, current=project_key)
    latest = store.latest(project_key)
    if latest is None:
        body = (
            f"<p class='eyebrow'>project</p><h1 class='display'>{html.escape(project_key)}</h1>"
            "<div class='card empty'>No snapshots for this project yet. Run "
            f"<span class='mono'>sak project {html.escape(project_key)}</span>.</div>"
        )
        return _layout(project_key, body, nav=nav)

    measures = json.loads(latest.get("measures_json") or "{}")
    by_type = json.loads(latest.get("by_type_json") or "{}")
    stats = json.loads(latest.get("stats_json") or "{}") or {}
    type_counts = {
        str(key): int(value or 0)
        for key, value in (stats.get("by_type") or by_type).items()
    }
    severity_counts = {
        str(key): int(value or 0)
        for key, value in (stats.get("by_severity") or {}).items()
    }
    total_issues = int(stats.get("total") or latest.get("issues_total") or 0)
    history = store.history(project_key)
    coverage_points: list[float] = []
    issue_points: list[float] = []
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

    def when_cell(snapshot: dict[str, Any]) -> str:
        when = _rel_time(snapshot.get("created_at"))
        repo = snapshot.get("repo")
        number = snapshot.get("pull_request")
        if repo and number:
            return f"<a href='/pr/{html.escape(repo)}/{number}'>{when}</a>"
        return when

    rows = "".join(
        "<tr><td class='mono dim'>{when}</td><td class='mono'>{branch}</td>"
        "<td>{gate}</td><td class='num'>{issues}</td>"
        "<td class='mono dim'>{degraded}</td></tr>".format(
            when=when_cell(snapshot),
            branch=html.escape(snapshot.get("branch") or "—"),
            gate=_pill(snapshot.get("gate_status")),
            issues=snapshot.get("issues_total") or 0,
            degraded="yes" if snapshot.get("degraded") else "no",
        )
        for snapshot in reversed(history)
    )
    prs = store.pull_requests(project_key)
    pr_section = ""
    if prs:
        pr_rows = "".join(
            "<tr><td><a href='/pr/{repo}/{number}'>#{number}</a></td>"
            "<td class='mono'>{repo}</td><td>{gate}</td>"
            "<td class='num'>{issues}</td><td>{verdict}</td>"
            "<td class='mono dim'>{when}</td></tr>".format(
                repo=html.escape(pr.get("repo") or "—"),
                number=pr.get("pull_request"),
                gate=_pill(pr.get("gate_status")),
                issues=pr.get("issues_total") or 0,
                verdict=_verdict_pill(pr.get("verdict")),
                when=_rel_time(pr.get("created_at")),
            )
            for pr in prs
        )
        pr_section = (
            "<h2>pull request reports</h2>"
            "<div class='card' style='padding:6px 10px'><div class='tablewrap'><table>"
            "<caption class='sr-only'>Pull request reports</caption>"
            "<thead><tr><th scope='col'>PR</th><th scope='col'>repository</th>"
            "<th scope='col'>gate</th><th scope='col' style='text-align:right'>issues</th>"
            "<th scope='col'>verdict</th><th scope='col'>recorded</th>"
            f"</tr></thead><tbody>{pr_rows}</tbody></table></div></div>"
        )
    chips = "".join(
        f"<span class='chip'>{html.escape(str(name))} <span class='muted'>=</span> "
        f"{html.escape(str(value))}</span>"
        for name, value in measures.items()
    )
    chips_html = chips or "<span class='muted'>none</span>"
    snapshot_issues = store.issues_for(latest["id"])
    previous = store.previous(project_key, latest["id"])
    prev_stats = json.loads(previous.get("stats_json") or "{}") if previous else {}
    prev_types = {
        str(key): int(value or 0)
        for key, value in (prev_stats.get("by_type") or {}).items()
    }

    def delta(kind: str) -> str:
        if not previous:
            return ""
        if kind == "total":
            before = int(prev_stats.get("total") or previous.get("issues_total") or 0)
            after = total_issues
        else:
            before = prev_types.get(kind, 0)
            after = type_counts.get(kind, 0)
        return _delta_html(after - before)

    kpis = (
        "<div class='kpi'>"
        + _kpi(total_issues, "unresolved issues", delta("total"))
        + _kpi(type_counts.get("BUG", 0), "bugs", delta("BUG"))
        + _kpi(type_counts.get("VULNERABILITY", 0), "vulnerabilities", delta("VULNERABILITY"))
        + _kpi(type_counts.get("CODE_SMELL", 0), "code smells", delta("CODE_SMELL"))
        + _kpi(len(history), "snapshots in history")
        + "</div>"
    )
    issues_html = _issues_section(
        snapshot_issues,
        project_key=project_key,
        host=latest.get("host"),
        snapshot_id=latest["id"],
        base_path=f"/project/{quote(project_key)}",
        filters=query,
        server_total=total_issues,
    )
    charts = (
        "<div class='grid two'>"
        "<div class='card'><h2 class='first'>issues by severity</h2>"
        f"{_distribution_html(severity_counts, SEVERITY_COLORS)}</div>"
        "<div class='card'><h2 class='first'>issues by type</h2>"
        f"{_distribution_html(type_counts, TYPE_COLORS)}</div>"
        "<div class='card'><h2 class='first'>new coverage trend</h2>"
        f"{_trend_svg(coverage_points, 'new coverage %', 'cov')}</div>"
        "<div class='card'><h2 class='first'>unresolved issue trend</h2>"
        f"{_trend_svg(issue_points, 'issues', 'iss')}</div>"
        "</div>"
    )
    host = (latest.get("host") or "").rstrip("/")
    sonar_link = (
        f" &middot; <a href='{html.escape(host + '/dashboard?id=' + quote(project_key))}' "
        "target='_blank' rel='noreferrer'>open in SonarQube &#8599;</a>"
        if host
        else ""
    )
    body = (
        f"<p class='eyebrow'>project &middot; {_pill(latest.get('gate_status'))} &middot; "
        f"{html.escape(latest.get('branch') or 'default branch')} &middot; "
        f"{_rel_time(latest.get('created_at'))}{sonar_link}</p>"
        f"<h1 class='display'>{html.escape(project_key)}</h1>"
        + kpis
        + charts
        + "<h2>unresolved issues</h2>"
        + issues_html
        + pr_section
        + "<h2>latest measures</h2>"
        f"<div class='chips'>{chips_html}</div>"
        + "<h2>snapshots</h2>"
        "<div class='card' style='padding:6px 10px'><div class='tablewrap'><table>"
        "<caption class='sr-only'>Snapshots</caption>"
        "<thead><tr><th scope='col'>time</th><th scope='col'>branch</th>"
        "<th scope='col'>gate</th>"
        "<th scope='col' style='text-align:right'>issues</th>"
        "<th scope='col'>degraded</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div></div>"
        "<p class='muted mono' style='margin-top:26px'><a href='/'>&larr; overview</a></p>"
    )
    crumbs = _crumbs([("Overview", "/"), (project_key, None)])
    return _layout(
        project_key,
        body,
        nav=nav,
        updated=latest.get("created_at"),
        crumbs=crumbs,
    )


def _pr_page(
    store: HistoryStore, repo: str, number: int, query: dict[str, str] | None = None
) -> str:
    query = query or {}
    nav = _nav(store)
    snapshot = store.latest_pr(repo, number)
    if snapshot is None:
        body = (
            f"<p class='eyebrow'>pull request</p><h1 class='display'>{html.escape(repo)} "
            f"#{number}</h1>"
            "<div class='card empty'>No report recorded for this pull request yet. Run "
            f"<span class='mono'>sak report --repo {html.escape(repo)} --pr {number}</span>.</div>"
        )
        return _layout(f"{repo} #{number}", body, nav=nav)
    nav = _nav(store, current=snapshot.get("project_key"))
    stats = json.loads(snapshot.get("stats_json") or "{}") or {}
    type_counts = {
        str(key): int(value or 0) for key, value in (stats.get("by_type") or {}).items()
    }
    severity_counts = {
        str(key): int(value or 0)
        for key, value in (stats.get("by_severity") or {}).items()
    }
    issues_html = _issues_section(
        snapshot["issues"],
        project_key=snapshot.get("project_key") or "",
        host=snapshot.get("host"),
        snapshot_id=snapshot["id"],
        base_path=f"/pr/{quote(repo)}/{number}",
        filters=query,
        server_total=int(stats.get("total") or snapshot.get("issues_total") or 0),
    )
    project_key = html.escape(snapshot.get("project_key") or "")
    project_link = (
        f" &middot; <a href='/project/{project_key}'>{project_key}</a>"
        if project_key
        else ""
    )
    body = (
        "<p class='eyebrow'>pull request &middot; "
        f"{_rel_time(snapshot.get('created_at'))}{project_link}</p>"
        f"<h1 class='display'>{html.escape(repo)} <span class='dim'>#{number}</span></h1>"
        "<div class='grid'>"
        "<div class='card stat'><div class='value' style='font-size:20px'>"
        f"{_verdict_pill(snapshot.get('verdict'))}</div>"
        "<div class='label eyebrow'>verdict</div></div>"
        "<div class='card stat'><div class='value' style='font-size:20px'>"
        f"{_pill(snapshot.get('gate_status'))}</div>"
        "<div class='label eyebrow'>quality gate</div></div>"
        "<div class='card stat'>"
        f"<div class='value'>{snapshot.get('issues_total') or 0}</div>"
        "<div class='label eyebrow'>new code issues</div></div>"
        "</div>"
    )
    if type_counts or severity_counts:
        body += (
            "<div class='kpi'>"
            + _kpi(type_counts.get("BUG", 0), "bugs")
            + _kpi(type_counts.get("VULNERABILITY", 0), "vulnerabilities")
            + _kpi(type_counts.get("CODE_SMELL", 0), "code smells")
            + "</div>"
            "<div class='grid two'>"
            "<div class='card'><h2 class='first'>by severity</h2>"
            f"{_distribution_html(severity_counts, SEVERITY_COLORS)}</div>"
            "<div class='card'><h2 class='first'>by type</h2>"
            f"{_distribution_html(type_counts, TYPE_COLORS)}</div>"
            "</div>"
        )
    body += (
        "<h2>issues</h2>"
        f"{issues_html}"
        "<p class='muted mono' style='margin-top:26px'><a href='/'>&larr; overview</a></p>"
    )
    crumb_items: list[tuple[str, str | None]] = [("Overview", "/")]
    if snapshot.get("project_key"):
        crumb_items.append(
            (snapshot["project_key"], f"/project/{quote(snapshot['project_key'])}")
        )
    crumb_items.append((f"{repo} #{number}", None))
    return _layout(
        f"{repo} #{number}",
        body,
        nav=nav,
        updated=snapshot.get("created_at"),
        crumbs=_crumbs(crumb_items),
    )


def _file_page(
    store: HistoryStore,
    project_key: str,
    component: str,
    query: dict[str, str] | None = None,
) -> str:
    query = query or {}
    nav = _nav(store, current=project_key)
    try:
        snapshot_id = int(query.get("snap") or 0)
    except ValueError:
        snapshot_id = 0
    snapshot = (
        store.snapshot_by_id(snapshot_id)
        if snapshot_id
        else store.latest(project_key)
    )
    if snapshot is None or (snapshot.get("project_key") or "") != project_key:
        body = (
            f"<p class='eyebrow'>file</p><h1 class='display'>{html.escape(component)}</h1>"
            "<div class='card empty'>No snapshot found for this file. "
            "Run <span class='mono'>sak project</span> first.</div>"
        )
        return _layout(component, body, nav=nav)
    issues = [
        issue
        for issue in store.issues_for(snapshot["id"])
        if (issue.get("component") or "") == component
    ]
    blocks = "".join(_issue_block(issue) for issue in issues)
    body = (
        f"<p class='eyebrow'>file &middot; {len(issues)} issue"
        f"{'' if len(issues) == 1 else 's'} &middot; "
        f"{_rel_time(snapshot.get('created_at'))}</p>"
        f"<h1 class='display'>{html.escape(component)}</h1>"
        f"<p class='mono dim'><a href='/project/{quote(project_key)}'>"
        f"&larr; {html.escape(project_key)}</a></p>"
        "<div class='card'>"
        f"{blocks or '<p class=empty>no issues recorded for this file</p>'}"
        "</div>"
    )
    crumbs = _crumbs(
        [
            ("Overview", "/"),
            (project_key, f"/project/{quote(project_key)}"),
            (component, None),
        ]
    )
    return _layout(
        component,
        body,
        nav=nav,
        updated=snapshot.get("created_at"),
        crumbs=crumbs,
    )


def _severity_pill(severity: str | None) -> str:
    value = (severity or "INFO").upper()
    css = f"sev-{value}" if value in SEVERITY_ORDER else "sev-INFO"
    return f"<span class='pill sev {css}'>{html.escape(value)}</span>"


def _issue_block(issue: dict[str, Any]) -> str:
    line = issue.get("line")
    header = (
        "<p class='head'>"
        f"{_severity_pill(issue.get('severity'))}"
        f"<span class='pill neutral'>{html.escape(issue.get('type') or '')}</span>"
        f"<span class='where'>{html.escape(str(line)) if line else ''}</span>"
        "</p>"
        f"<p class='meta'><span class='mono dim'>{html.escape(issue.get('rule') or '')}</span> "
        f"&middot; {html.escape(issue.get('message') or '')}</p>"
    )
    return f"<div class='issue'>{header}{_snippet_html(issue.get('snippet_json'))}</div>"


def _kpi(count: int, label: str, delta: str = "") -> str:
    return (
        f"<div class='card'><div class='num'>{count}</div>"
        f"<div class='label eyebrow'>{html.escape(label)}</div>{delta}</div>"
    )


def _delta_html(diff: int) -> str:
    if diff == 0:
        return "<div class='delta flat'>0 vs previous snapshot</div>"
    css = "up" if diff > 0 else "down"
    sign = "+" if diff > 0 else ""
    return f"<div class='delta {css}'>{sign}{diff} vs previous snapshot</div>"


def _distribution_html(counts: dict[str, int], colors: dict[str, str]) -> str:
    merged = {
        str(name): int(count or 0)
        for name, count in counts.items()
        if int(count or 0) > 0
    }
    if not merged:
        return "<p class='muted'>No issues in this snapshot.</p>"
    total = sum(merged.values())
    ordered = sorted(merged.items(), key=lambda item: -item[1])
    bar = "".join(
        f"<span style='width:{count / total * 100:.1f}%;"
        f"background:{colors.get(name, '#9aa0a6')}'></span>"
        for name, count in ordered
    )
    legend = "".join(
        f"<li><i style='background:{colors.get(name, '#9aa0a6')}'></i>"
        f"{html.escape(name)} <b>{count}</b> {count / total * 100:.0f}%</li>"
        for name, count in ordered
    )
    return f"<div class='dist-bar'>{bar}</div><ul class='legend'>{legend}</ul>"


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
    return "<pre class='code'>" + "\n".join(rows) + "</pre>"


def _trend_svg(values: list[float], label: str, uid: str, width: int = 520, height: int = 150) -> str:
    if len(values) < 2:
        return (
            f"<p class='muted trend-note'>Not enough snapshots for a "
            f"{html.escape(label)} trend yet.</p>"
        )
    pad = 18
    low, high = min(values), max(values)
    span = (high - low) or 1.0
    step = (width - 2 * pad) / (len(values) - 1)
    points = [
        (pad + index * step, pad + (height - 2 * pad) * (1 - (value - low) / span))
        for index, value in enumerate(values)
    ]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    area = f"{pad},{height - pad} {line} {width - pad},{height - pad}"
    grid = "".join(
        f"<line x1='{pad}' y1='{y:.1f}' x2='{width - pad}' y2='{y:.1f}' "
        "stroke='rgba(255,255,255,.06)' stroke-width='1'/>"
        for y in (pad + (height - 2 * pad) * ratio for ratio in (0.25, 0.5, 0.75))
    )
    end_x, end_y = points[-1]
    return (
        f"<svg class='trend' viewBox='0 0 {width} {height}' role='img' "
        f"aria-label='{html.escape(label)} trend'>"
        f"<defs><linearGradient id='g-{uid}' x1='0' y1='0' x2='0' y2='1'>"
        "<stop offset='0' stop-color='#3279f9' stop-opacity='.32'/>"
        "<stop offset='1' stop-color='#3279f9' stop-opacity='0'/>"
        "</linearGradient></defs>"
        f"{grid}"
        f"<polygon points='{area}' fill='url(#g-{uid})'/>"
        f"<polyline points='{line}' fill='none' stroke='#8ab4f8' stroke-width='2' "
        "stroke-linejoin='round' stroke-linecap='round'/>"
        f"<circle cx='{end_x:.1f}' cy='{end_y:.1f}' r='3.5' fill='#8ab4f8'/>"
        "</svg>"
        f"<p class='muted mono trend-note'>{html.escape(label)}: {low:g} .. {high:g} "
        f"over {len(values)} snapshots</p>"
    )
