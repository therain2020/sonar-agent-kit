"""Environment diagnostics for configuration, credentials, and reachability."""

from __future__ import annotations

import shutil
from pathlib import Path

from .config import config_path, load_config
from .credentials import get_token
from .http import HttpClient, HttpError, hostname


def run_doctor() -> int:
    cfg = load_config()
    failures = 0

    def report(ok: bool, label: str, detail: str = "") -> None:
        nonlocal failures
        if not ok:
            failures += 1
        status = "ok  " if ok else "FAIL"
        suffix = f" - {detail}" if detail else ""
        print(f"[{status}] {label}{suffix}")

    path = config_path()
    report(path.exists(), "config file", str(path) if path.exists() else "run: sak init")

    sonar = cfg.get("sonar") or {}
    host = sonar.get("host") or ""
    report(bool(host), "sonar host", host or "run: sak init")

    token, source = get_token("sonar")
    report(token is not None, "sonar token", source or "run: sak auth set sonar")

    github_token, github_source = get_token("github")
    auth_mode = (cfg.get("ci") or {}).get("auth", "auto")
    gh_available = shutil.which("gh") is not None
    if github_token:
        report(True, "github auth", f"pat ({github_source})")
    elif auth_mode in ("gh", "auto") and gh_available:
        report(True, "github auth", "gh cli available")
    else:
        report(False, "github auth", "no PAT and no gh cli; run: sak auth set github")

    ca_bundle = sonar.get("ca_bundle")
    if ca_bundle:
        report(Path(ca_bundle).exists(), "ca bundle", ca_bundle)

    if host and token:
        try:
            client = HttpClient({hostname(host)}, ca_bundle=ca_bundle, timeout=5)
            version = client.get_text(
                host.rstrip("/") + "/api/server/version", token=token
            ).strip()
            report(True, "sonar reachable", f"version {version}")
        except (HttpError, OSError, ValueError) as exc:
            report(False, "sonar reachable", str(exc))

    if failures:
        print(f"\n{failures} check(s) failed")
        return 2
    print("\nall checks passed")
    return 0
