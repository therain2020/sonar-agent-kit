# Changelog

All notable changes to this project are documented in this file.

## 0.0.1 - 2026-12-04

Initial release: read-only local SonarQube / GitHub CI bridge for AI agents.

### Added

- `sak init` — interactive and `--non-interactive` setup wizard; persists host,
  repo→project mapping, GitHub auth mode, and dashboard port.
- `sak auth set|status|delete` — Sonar and GitHub tokens in the Windows
  Credential Manager, masked status output, environment-variable fallback.
- `sak audit [--json]` — endpoints, hosts, HTTP methods, dependencies, and
  storage locations for security approval.
- `sak doctor` — config, credential, `gh` availability, and Sonar reachability
  checks.
- `sak report --repo o/r --pr N [--json] [--full] [--no-cache]` — joint CI +
  Sonar digest (`sak.report/1`) with verdict and exit codes `0`/`1`/`2`.
- `sak project <key>` and `sak issues <key>` — quality gate, measures, and
  unresolved issue views (`sak.project/1`, `sak.issues/1`).
- Sonar client with capability probing and Community Edition fallbacks
  (PR → project-wide → new-code filter → unresolved).
- GitHub provider: PR head commit and commit check-runs, Sonar check pattern
  matching (`*sonar*` by default).
- Issue code context from the local git working copy: ±3 lines around each
  issue in `report` / `issues` output and JSON, with automatic checkout
  validation (PR head commit / branch) and `git checkout` hints on mismatch.
- Local SQLite history store (metadata plus bounded snippets) with
  `--no-cache` opt-out.
- Dashboard shows the complete issue set per snapshot (no sampling):
  server-side pagination (25/page), severity/type/search filters, per-file
  drilldown pages with the highlighted code, KPI deltas against the previous
  snapshot, portfolio totals across projects, and a print stylesheet. No
  auto-refresh; a global project navigation sits in the header.
- Reporting KPIs: exact issue counts by type and severity come from Sonar
  facets (`sak.project/1` and `sak.report/1` now carry `stats`), rendered as
  KPI tiles plus distribution bars with percentages.
- Dashboard polish: breadcrumbs, sortable table headers, numbered pagination,
  relative timestamps with full ISO tooltips, fixed-width (colgroup) issue
  columns, grouped severity/type filters, compact rows with ellipsized file
  paths, landmark and table semantics for accessibility, SonarQube deep
  links, and a notice when a snapshot holds fewer issues than the analysis
  reports. Charts and KPI statistics sit above the issue table.
- Fix dashboard scrollbars (cards no longer become scroll containers; tables
  scroll only inside their wrapper; thin themed scrollbar styling), preserve
  sort state when filtering, add explicit "all types" / "all severities" /
  reset controls, and expose `aria-sort` on sortable headers.
- Linux support: tokens are stored in libsecret via `secret-tool`
  (`service=sak, account=sonar|github`), with silent environment-variable
  fallback when the tool is absent; add Linux classifiers and docs.
- `sak auth set` strips a UTF-8 BOM/whitespace picked up when piping tokens
  on Windows (found during real-environment testing).
- `sak serve` — read-only dashboard on `127.0.0.1` with inline SVG trends,
  CSP `default-src 'self'`, no JavaScript or external assets.
- Documentation: `README.md`, `docs/SECURITY.md`, `docs/agent.md`, LICENSE
  (Apache-2.0), CI test suite (pytest, no runtime dependencies).
