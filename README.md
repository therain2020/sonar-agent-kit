# sonar-agent-kit (`sak`)

[![CI](https://github.com/therain2020/sonar-agent-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/therain2020/sonar-agent-kit/actions/workflows/ci.yml)

> **Unofficial.** `sonar-agent-kit` is a community tool. It is not affiliated
> with, sponsored by, or endorsed by SonarSource. "SonarQube" and "SonarCloud"
> are trademarks of SonarSource S.A.

Read-only local CLI that lets AI coding agents fetch SonarQube CI results and reports without the token ever leaving the developer machine.

Status: `0.0.1` — M0–M3 complete: setup/auth/diagnostics, Sonar+GitHub data plane, local dashboard, security docs and wheel packaging.

## Security posture

- **Token never leaves the machine.** Tokens live in the OS credential store — Windows Credential Manager (`sak/sonar-token`, `sak/github-token`) or, on Linux, libsecret via `secret-tool` — with environment variables as a documented fallback. The CLI reads them at runtime; they are never printed, logged, or passed as CLI arguments.
- **Read-only.** The HTTP client only issues GET requests. There is no code path that can write to SonarQube.
- **Zero new outbound connections.** Hosts are allowlisted in the HTTP client: the configured SonarQube host and the configured CI host only. No telemetry.
- **Zero runtime dependencies.** Pure Python standard library; credential access goes through `ctypes` directly to `advapi32`.
- **Auditable.** `sak audit` prints the exact endpoints, hosts, HTTP methods, dependencies, and storage locations. See `docs/SECURITY.md` for the full approval package.

## Install

```bash
pip install sonar-agent-kit            # PyPI: https://pypi.org/project/sonar-agent-kit/
```

Offline / air-gapped installs: download the wheel from the
[releases page](https://github.com/therain2020/sonar-agent-kit/releases) and
`pip install ./sonar_agent_kit-0.0.1-py3-none-any.whl`.

Python 3.9+; no runtime dependencies.

### Platform support

| Platform | Token storage | Notes |
|---|---|---|
| Windows | Credential Manager (`ctypes`, no extra tools) | Full support |
| Linux | libsecret via `secret-tool` (install `libsecret-tools`) | Full support; falls back to `SONAR_TOKEN`/`GITHUB_TOKEN` when `secret-tool` is missing |
| macOS | None yet | Use the environment-variable fallback |

Container image (published from the release tag):

```bash
docker run --rm ghcr.io/therain2020/sonar-agent-kit:0.0.1 --version
docker run --rm -e SONAR_TOKEN -v "$PWD:/repo" -w /repo \
  ghcr.io/therain2020/sonar-agent-kit:0.0.1 report --repo owner/name --pr 123
```

Linux quickstart:

```bash
sudo apt install libsecret-tools     # Debian/Ubuntu; needs a running secret service
pip install sonar-agent-kit
sak init && sak auth set sonar && sak doctor
```

## Quickstart

```powershell
sak init                                  # interactive setup wizard
sak auth set sonar                        # reads token from stdin / hidden prompt
sak auth set github                       # optional: PAT (auto-detects gh CLI too)
sak doctor                                # environment check
sak audit                                 # endpoint + dependency inventory
sak report --repo owner/name --pr 123     # joint CI + Sonar digest
sak serve                                 # dashboard at http://127.0.0.1:8765
```

Non-interactive setup:

```powershell
sak init --non-interactive --sonar-host https://sonar.internal `
  --repo owner/name --project-key org:project --github-auth auto
```

## Commands (0.0.1)

| Command | Purpose |
|---|---|
| `sak init` | Configure Sonar host, repo→project mapping, GitHub auth mode, dashboard port |
| `sak auth set sonar\|github` | Store a token in the Windows Credential Manager |
| `sak auth status` | Show masked token status and source |
| `sak auth delete sonar\|github` | Remove a stored token |
| `sak report --repo o/r --pr N [--json] [--full] [--no-cache] [--repo-path P]` | Joint CI + Sonar digest with code context from the local checkout |
| `sak project <key> [--branch B] [--json] [--no-cache]` | Quality gate, measures, unresolved issue count |
| `sak issues <key> [--type T] [--severity S] [--branch B] [--json] [--repo-path P]` | Unresolved issues with code context |
| `sak serve [--port 8765]` | Local read-only dashboard (127.0.0.1 only) |
| `sak audit [--json]` | Print endpoint/host/method/dependency inventory |
| `sak doctor` | Check config, credentials, `gh` availability, Sonar reachability |

## Exit codes (`report`)

`0` pass · `1` fail (Sonar check failure or quality gate `ERROR`) · `2` unknown: tool, network, or configuration error, or no analysis result (`gate: NONE`).

When no Sonar-related CI check exists, the quality gate is authoritative. Community Edition (no PR analysis) degrades automatically to project-wide queries and the report is marked `degraded: true` with a reason.

## Issue code context

Issues alone (`file:line`) are hard to act on, so `report` and `issues` read a
few lines of real code (±3 by default, `report.snippet_context`) from the
**local git working copy** — no new network endpoint, no source upload.

The CLI validates the checkout first:

- `report`: local `HEAD` must equal the analyzed PR commit, otherwise
  `local.status = "mismatch"` and the hint says `git checkout <branch/commit>`;
  no snippet is attached until the branch is switched.
- `issues --branch`: the current branch must match the `--branch` value.

The repository is found from `--repo-path`, then `ci.local_repos[repo]` in the
config, then by walking up from the current directory. Bounded snippets are
stored with the issue in the local history database and highlighted in the
dashboard's PR page.

## Dashboard

`sak serve` renders a read-only dashboard from the local history database
(`%LOCALAPPDATA%\sonar-agent-kit\history.db`) populated by previous `report`
and `project` runs. It binds to `127.0.0.1` only, serves no JavaScript or
external assets, and sets `Content-Security-Policy` with inline styles only
(`style-src 'self' 'unsafe-inline'`, `script-src 'none'`).
Pages: overview (portfolio KPIs, pull request reports, projects), per-project
KPI tiles with deltas vs the previous snapshot, type/severity distribution
bars (exact counts from Sonar facets), the **complete** issue list with
server-side pagination (25/page), severity/type/search filters and per-file
drilldown pages that show the highlighted code, trends (inline SVG), and a
per-PR view using the same table. JSON mirrors at `/api/projects`,
`/api/project/<key>`, `/api/pr/<owner>/<repo>/<n>`; a print stylesheet makes
pages screenshot/report friendly.

## For AI agents

Give the agent the exit-code contract, not the token: see `docs/agent.md` for
the CLAUDE.md snippet, and `.claude/skills/sonar-report/SKILL.md` for a sample
skill. Add `sak` to the agent's Bash allowlist (e.g. `Bash(sak:*)`).

## Development

```powershell
pip install pytest
python -m pytest           # 86 tests, mock Sonar + GitHub servers, no network
python -m pip wheel . --no-deps --no-build-isolation -w dist
```

Layout: `src/sak/` (core), `tests/`, `docs/`.

## License

Apache-2.0 — see `LICENSE`.
