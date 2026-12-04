"""Self-audit: what sak can reach, how, with what, and where it stores data.

Output is designed to double as security-approval material.
"""

from __future__ import annotations

from typing import Any

from . import __version__
from .config import config_path, history_path, load_config
from .credentials import ENV_VARS, TARGET_PREFIX
from .http import hostname

ENDPOINTS: list[dict[str, str]] = [
    {"method": "GET", "provider": "sonar", "path": "/api/server/version", "purpose": "version and reachability"},
    {"method": "GET", "provider": "sonar", "path": "/api/system/status", "purpose": "edition detection"},
    {"method": "GET", "provider": "sonar", "path": "/api/qualitygates/project_status", "purpose": "quality gate status"},
    {"method": "GET", "provider": "sonar", "path": "/api/issues/search", "purpose": "issue list (read-only)"},
    {"method": "GET", "provider": "sonar", "path": "/api/projects/search", "purpose": "project lookup"},
    {"method": "GET", "provider": "sonar", "path": "/api/measures/component", "purpose": "metrics"},
    {"method": "GET", "provider": "github", "path": "/repos/{owner}/{repo}/pulls/{number}", "purpose": "pull request head commit"},
    {"method": "GET", "provider": "github", "path": "/repos/{owner}/{repo}/commits/{sha}/check-runs", "purpose": "CI check results"},
]


def collect() -> dict[str, Any]:
    cfg = load_config()
    hosts = set()
    for url in (
        (cfg.get("sonar") or {}).get("host"),
        (cfg.get("ci") or {}).get("host"),
    ):
        if url:
            hosts.add(hostname(url))
    return {
        "tool": "sak",
        "version": __version__,
        "http_methods": sorted({endpoint["method"] for endpoint in ENDPOINTS}),
        "allowed_hosts": sorted(hosts),
        "endpoints": ENDPOINTS,
        "runtime_dependencies": [],
        "telemetry": False,
        "storage": {
            "config": str(config_path()),
            "history_db": str(history_path()),
            "credentials": [
                f"windows-credential-manager:{TARGET_PREFIX}{name}"
                for name in sorted(ENV_VARS)
            ],
        },
    }


def render_text(data: dict[str, Any]) -> str:
    lines = [
        f"tool: {data['tool']} {data['version']}",
        f"http methods: {', '.join(data['http_methods'])} (read-only)",
        f"runtime dependencies: {len(data['runtime_dependencies'])}",
        f"telemetry: {'yes' if data['telemetry'] else 'no'}",
        "",
        "allowed hosts:",
    ]
    if data["allowed_hosts"]:
        lines += [f"  - {host}" for host in data["allowed_hosts"]]
    else:
        lines.append("  (none configured - run: sak init)")
    lines += ["", "endpoints:"]
    lines += [
        f"  {entry['method']:4s} {entry['provider']:6s} {entry['path']}  # {entry['purpose']}"
        for entry in data["endpoints"]
    ]
    lines += ["", "storage:"]
    lines.append(f"  config: {data['storage']['config']}")
    lines.append(f"  history_db: {data['storage']['history_db']}")
    for item in data["storage"]["credentials"]:
        lines.append(f"  credential: {item}")
    return "\n".join(lines)
