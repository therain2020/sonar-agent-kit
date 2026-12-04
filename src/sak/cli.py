from __future__ import annotations

import argparse
import getpass
import json
import sys
from typing import Any

from . import __version__
from .audit import collect as collect_audit, render_text as render_audit
from .ci.base import CIError
from .config import load_config, save_config
from .credentials import (
    AUTH_MODES,
    ENV_VARS,
    CredentialError,
    clean_token,
    delete_token,
    get_token,
    mask,
    set_token,
)
from .digest import (
    DigestError,
    build_issues,
    build_project,
    build_report,
    render_issues_text,
    render_project_text,
    render_report_text,
)
from .doctor import run_doctor
from .http import BlockedHostError, HttpError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sak",
        description="Read-only local bridge from AI agents to SonarQube CI results and reports.",
    )
    parser.add_argument("--version", action="version", version=f"sak {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="initialize configuration")
    init.add_argument("--non-interactive", action="store_true")
    init.add_argument("--sonar-host", help="e.g. https://sonar.internal")
    init.add_argument("--repo", help="repository, owner/name")
    init.add_argument("--project-key", help="SonarQube project key for --repo")
    init.add_argument("--github-auth", choices=AUTH_MODES)
    init.add_argument("--port", type=int)
    init.add_argument("--repo-path", help="local repository working copy for this repo")
    init.add_argument("--token-stdin", action="store_true", help="read Sonar token from stdin")
    init.set_defaults(func=cmd_init)

    auth = sub.add_parser("auth", help="manage stored tokens")
    auth_sub = auth.add_subparsers(dest="auth_command", required=True)
    auth_set = auth_sub.add_parser("set", help="store a token")
    auth_set.add_argument("name", choices=sorted(ENV_VARS))
    auth_status = auth_sub.add_parser("status", help="show masked token status")
    auth_delete = auth_sub.add_parser("delete", help="remove a stored token")
    auth_delete.add_argument("name", choices=sorted(ENV_VARS))
    auth_set.set_defaults(func=cmd_auth_set)
    auth_status.set_defaults(func=cmd_auth_status)
    auth_delete.set_defaults(func=cmd_auth_delete)

    report = sub.add_parser("report", help="joint CI + Sonar digest for a pull request")
    report.add_argument("--repo", required=True, help="repository, owner/name")
    report.add_argument("--pr", type=int, required=True, help="pull request number")
    report.add_argument("--project-key", help="override the configured Sonar project key")
    report.add_argument("--repo-path", help="local repository working copy for issue code context")
    report.add_argument("--json", action="store_true")
    report.add_argument("--full", action="store_true", help="list every issue, not just the first 5")
    report.add_argument("--no-cache", action="store_true", help="do not write a dashboard snapshot")
    report.set_defaults(func=cmd_report)

    project = sub.add_parser("project", help="quality gate, metrics, and unresolved issue count")
    project.add_argument("key", help="Sonar project key")
    project.add_argument("--branch")
    project.add_argument("--repo-path", help="local repository working copy for issue code context")
    project.add_argument("--json", action="store_true")
    project.add_argument("--no-cache", action="store_true", help="do not write a dashboard snapshot")
    project.set_defaults(func=cmd_project)

    issues = sub.add_parser("issues", help="list unresolved issues")
    issues.add_argument("key", help="Sonar project key")
    issues.add_argument("--type", dest="types", help="comma-separated, e.g. BUG,VULNERABILITY")
    issues.add_argument("--severity", dest="severities", help="comma-separated, e.g. BLOCKER,CRITICAL")
    issues.add_argument("--branch")
    issues.add_argument("--repo-path", help="local repository working copy for issue code context")
    issues.add_argument("--limit", type=int, default=100)
    issues.add_argument("--json", action="store_true")
    issues.set_defaults(func=cmd_issues)

    audit = sub.add_parser("audit", help="print endpoint, host, and dependency inventory")
    audit.add_argument("--json", action="store_true")
    audit.set_defaults(func=cmd_audit)

    serve = sub.add_parser("serve", help="start the local read-only dashboard on 127.0.0.1")
    serve.add_argument("--port", type=int, help="override the configured dashboard port")
    serve.set_defaults(func=cmd_serve)

    doctor = sub.add_parser("doctor", help="check configuration, credentials, and reachability")
    doctor.set_defaults(func=cmd_doctor)

    return parser


def _prompt(label: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    value = input(f"{label}{suffix}: ").strip()
    return value or default


def cmd_init(args: argparse.Namespace) -> int:
    cfg = load_config()

    if args.non_interactive:
        required = {
            "--sonar-host": args.sonar_host,
            "--repo": args.repo,
            "--project-key": args.project_key,
        }
        missing = [flag for flag, value in required.items() if not value]
        if missing:
            print(f"error: missing required options: {', '.join(missing)}", file=sys.stderr)
            return 2
        host = args.sonar_host
        repo = args.repo
        project_key = args.project_key
        auth_mode = args.github_auth or cfg["ci"]["auth"]
        port = args.port or cfg["dashboard"]["port"]
        repo_path = args.repo_path
        token = clean_token(sys.stdin.readline()) if args.token_stdin else None
    else:
        if not sys.stdin.isatty():
            print(
                "error: interactive init needs a TTY; use --non-interactive with flags",
                file=sys.stderr,
            )
            return 2
        host = _prompt("Sonar host URL", cfg["sonar"].get("host") or "https://sonar.example.com")
        existing = cfg["sonar"].get("projects") or {}
        repo = _prompt("Repo (owner/name)", next(iter(existing), ""))
        project_key = _prompt("Sonar project key for this repo", existing.get(repo, repo))
        auth_mode = _prompt(f"GitHub auth ({'/'.join(AUTH_MODES)})", cfg["ci"]["auth"])
        port = int(_prompt("Dashboard port", str(cfg["dashboard"]["port"])))
        repo_path = _prompt(
            "Local repo path (for issue code context, optional)",
            (cfg["ci"].get("local_repos") or {}).get(repo, ""),
        )
        token = getpass.getpass("Sonar token (leave empty to skip): ").strip() or None

    if not host.startswith(("http://", "https://")):
        print("error: sonar host must start with http:// or https://", file=sys.stderr)
        return 2
    if "/" not in repo:
        print("error: repo must be owner/name", file=sys.stderr)
        return 2
    if auth_mode not in AUTH_MODES:
        print(f"error: github auth must be one of {', '.join(AUTH_MODES)}", file=sys.stderr)
        return 2

    cfg["sonar"]["host"] = host.rstrip("/")
    cfg["sonar"].setdefault("projects", {})[repo] = project_key
    cfg["ci"]["auth"] = auth_mode
    cfg["ci"].setdefault("local_repos", {})
    if repo_path:
        cfg["ci"]["local_repos"][repo] = repo_path
    cfg["dashboard"]["port"] = int(port)
    path = save_config(cfg)

    if token:
        set_token("sonar", token)
        print("sonar token stored in Windows Credential Manager")

    print(f"config written to {path}")
    print(
        f"sonar host: {cfg['sonar']['host']} | {repo} -> {project_key} | "
        f"github auth: {auth_mode} | dashboard port: {port}"
    )
    return 0


def cmd_auth_set(args: argparse.Namespace) -> int:
    if sys.stdin.isatty():
        value = getpass.getpass(f"{args.name} token: ")
    else:
        value = sys.stdin.readline()
    value = clean_token(value)
    if not value:
        print("error: empty token", file=sys.stderr)
        return 2
    set_token(args.name, value)
    print(f"{args.name} token stored ({mask(value)})")
    return 0


def cmd_auth_status(args: argparse.Namespace) -> int:
    for name in sorted(ENV_VARS):
        token, source = get_token(name)
        if token:
            print(f"{name:6s} {mask(token):>10s}  source={source}")
        else:
            print(f"{name:6s} {'(none)':>10s}  set with: sak auth set {name}")
    return 0


def cmd_auth_delete(args: argparse.Namespace) -> int:
    removed = delete_token(args.name)
    print(f"{args.name} token {'removed' if removed else 'was not stored'}")
    return 0


def _split_list(value: str | None) -> list[str] | None:
    if not value:
        return None
    return [item.strip().upper() for item in value.split(",") if item.strip()]


def _record_snapshot(kind: str, data: dict[str, Any], cfg: dict[str, Any]) -> None:
    if not (cfg.get("history") or {}).get("enabled", True):
        return
    try:
        from .history import HistoryStore

        with HistoryStore() as store:
            if kind == "report":
                store.record_report(data)
            else:
                store.record_project(data)
    except Exception as exc:  # dashboard storage must never break a report
        print(f"warning: history snapshot not recorded: {exc}", file=sys.stderr)


def cmd_report(args: argparse.Namespace) -> int:
    cfg = load_config()
    report, exit_code = build_report(
        repo=args.repo,
        pr_number=args.pr,
        project_key=args.project_key,
        cfg=cfg,
        repo_path=args.repo_path,
    )
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(render_report_text(report, exit_code, full=args.full))
    if not args.no_cache:
        _record_snapshot("report", report, cfg)
    return exit_code


def cmd_project(args: argparse.Namespace) -> int:
    cfg = load_config()
    data = build_project(
        args.key, branch=args.branch, cfg=cfg, repo_path=args.repo_path
    )
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print(render_project_text(data))
    if not args.no_cache:
        _record_snapshot("project", data, cfg)
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from .config import history_path
    from .server import create_server

    cfg = load_config()
    port = args.port or int((cfg.get("dashboard") or {}).get("port") or 8765)
    try:
        httpd = create_server(port, history_path())
    except OSError as exc:
        print(f"error: cannot start dashboard on 127.0.0.1:{port}: {exc}", file=sys.stderr)
        return 2
    print(f"dashboard: http://127.0.0.1:{httpd.server_address[1]}  (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


def cmd_issues(args: argparse.Namespace) -> int:
    data = build_issues(
        args.key,
        types=_split_list(args.types),
        severities=_split_list(args.severities),
        branch=args.branch,
        limit=max(1, args.limit),
        cfg=load_config(),
        repo_path=args.repo_path,
    )
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print(render_issues_text(data))
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    data: dict[str, Any] = collect_audit()
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print(render_audit(data))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    return run_doctor()


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (CredentialError, BlockedHostError, HttpError, CIError, DigestError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
