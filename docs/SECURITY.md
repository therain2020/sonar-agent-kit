# Security overview (`sak` 0.0.1)

This document is written to double as security-approval material. It describes
exactly what the tool can reach, how credentials are handled, what is stored,
and how each guarantee can be verified.

## Scope

`sak` is a local, read-only CLI that fetches SonarQube quality-gate results,
issues, and GitHub CI checks for a pull request, and prints a structured
digest. It runs as the invoking user and has no server component beyond an
optional loopback-only dashboard.

## Guarantees

| ID | Guarantee | How it is enforced | How to verify |
|---|---|---|---|
| R1 | Tokens never leave the machine or reach the AI | Tokens are read from Windows Credential Manager (or env fallback) inside the CLI process; never printed, logged, or accepted as CLI arguments | `grep -rn "Authorization" src/` shows only the header build in `http.py`; `sak audit`; tests assert tokens never appear in output |
| R2 | Auditable source | Single repository, `src/sak/` only, **zero runtime third-party dependencies** (Python standard library only) | `sak audit --json` → `runtime_dependencies: []` |
| R3 | Read-only | `HttpClient` exposes only `get_text` / `get_json`; the HTTP method is hard-coded to `GET` | `grep -n 'method="GET"' src/sak/http.py`; `tests/test_audit.py::test_all_endpoints_are_get` |
| R4 | No new outbound connections | Host allowlist built from configured `sonar.host` and `ci.host`; any other host raises `BlockedHostError`; no telemetry | `sak audit` host list; `tests/test_http.py::test_blocked_host_rejected` |
| R5 | Credentials not on disk | Windows Credential Manager via `ctypes` (`CredReadW`/`CredWriteW`), never written to files; env vars are a documented fallback with a warning | `sak auth status` (masked); `grep` shows no file writes of tokens |
| R6 | Internal distribution | Build a wheel and install from a shared drive; no runtime dependencies means no supply-chain additions | `pip show sonar-agent-kit` → `Requires:` empty |
| R7 | Humans use the dashboard, agents use the CLI | `sak serve` binds `127.0.0.1` only; `sak report --json` is the agent interface with semantic exit codes | `tests/test_server.py::test_binds_loopback_only` |

## Network egress

Outbound requests are made only to hosts present in the configuration. All
requests use `GET` and carry `User-Agent: sak/0.0.1`.

| Provider | Method | Path | Purpose |
|---|---|---|---|
| Sonar | GET | `/api/server/version` | version and reachability |
| Sonar | GET | `/api/system/status` | edition detection |
| Sonar | GET | `/api/qualitygates/project_status` | quality gate status |
| Sonar | GET | `/api/issues/search` | issue list (read-only) |
| Sonar | GET | `/api/projects/search` | project lookup |
| Sonar | GET | `/api/measures/component` | metrics |
| GitHub | GET | `/repos/{owner}/{repo}/pulls/{number}` | pull request head commit |
| GitHub | GET | `/repos/{owner}/{repo}/commits/{sha}/check-runs` | CI check results |

`sonar.host` may be `https://<your-sonar-host>`; `ci.host` defaults to
`https://api.github.com` and can point at a GitHub Enterprise `.../api/v3`.
Custom CA bundles are supported via `sonar.ca_bundle` for internal PKI.

`gh auth token` is executed as a local subprocess only when GitHub auth mode
is `gh` or `auto` and no stored token exists. The token is read from stdout
and never logged.

## Credential handling

| Item | Location | Notes |
|---|---|---|
| Sonar token | Windows Credential Manager `sak/sonar-token` (Windows) or libsecret `service=sak, account=sonar` (Linux) | Written by `sak auth set sonar` |
| GitHub token | Windows Credential Manager `sak/github-token` (Windows) or libsecret `service=sak, account=github` (Linux) | Written by `sak auth set github` |
| Fallback | `SONAR_TOKEN` / `GITHUB_TOKEN` environment variables | Used only when no stored credential exists (including Linux without `secret-tool`) |
| `gh` CLI | `gh auth token` | Used only in `gh`/`auto` mode |

On Linux the credential backend shells out to `secret-tool` (libsecret). If the
tool is missing, reads silently fall back to environment variables and writes
fail with an explicit message; nothing is ever written to disk.

Status output is masked: `sak auth status` prints at most the last four
characters (`****abcd`).

## Data storage

| Path | Content | Sensitivity |
|---|---|---|
| `%APPDATA%\sonar-agent-kit\config.json` | Sonar host, repo→project mapping, auth mode, port, CA path | Non-sensitive configuration; **never contains tokens** |
| `%LOCALAPPDATA%\sonar-agent-kit\history.db` | Snapshot metadata (timestamps, gate statuses, measures, issue rule/severity/component/line/message) plus bounded code snippets read from the local working copy (±3 lines per issue, `--no-cache` opt-out) | Local-only; snippet content already exists on this machine |
| Windows Credential Manager | Tokens | OS-protected |

The history database is local-only, is read by the dashboard, and can be
deleted at any time without affecting the CLI. The `--no-cache` flag prevents
snapshot writes.

## Dashboard

- Binds to `127.0.0.1` only (configurable port, default 8765). Binding to any
  non-loopback host raises `ValueError`.
- Serves server-rendered HTML with no JavaScript, no external CDN, and
  `Content-Security-Policy: default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'none'`
  (inline CSS only; scripts and all other sources are blocked).
- Reads only the local SQLite history database; it never contacts the network
  and cannot mutate Sonar or GitHub state.

## Threat model (summary)

| Asset | Flow | Control |
|---|---|---|
| Sonar/GitHub tokens | Credential Manager → CLI process memory → `Authorization` header over TLS | Not printed, not stored, not passed as arguments; error messages do not include headers |
| Report data | Sonar/GitHub → CLI memory → stdout | Agent sees only the structured digest; nothing is uploaded |
| History data | CLI → local SQLite | Local machine only; dashboard on loopback |
| Issue code context | local git working copy → CLI memory → stdout / local SQLite | No new endpoint or upload; snippet is bounded and path-traversal guarded; checkout commit/branch validated before reading |
| Network egress | CLI → allowlisted hosts | Host allowlist + GET-only |

Trust boundary: an AI agent may execute `sak` but must not be able to read
credentials. If the agent's environment grants access to environment variables
or the credential store, restrict it at the deployment level (see below).

## Deployment recommendations

1. Add `sak` to the agent's shell allowlist, e.g. `Bash(sak:*)`.
2. Do not export `SONAR_TOKEN` / `GITHUB_TOKEN` in the agent's environment if
   you rely on the credential manager; otherwise prefer a least-privilege token.
3. Keep the dashboard on the loopback interface; access it on the developer
   machine only.
4. Distribute the wheel from a trusted internal location and pin the version.

## Approval checklist

- [ ] `sak audit` shows only the expected hosts and GET-only endpoints
- [ ] `sak audit` reports zero runtime dependencies and no telemetry
- [ ] Source tree reviewed: no write paths, no data uploads
- [ ] Token storage reviewed (`credentials.py`, Windows Credential Manager)
- [ ] Local code context reviewed (`local.py`: read-only file access, no network)
- [ ] Dashboard binding reviewed (`server.py`, loopback only)
- [ ] Test suite passes (`python -m pytest`)

## Reporting a vulnerability

Open a private security report with the maintainers of this repository. Do not
include real tokens; use redacted examples.
