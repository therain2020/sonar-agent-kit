---
name: sonar-report
description: Check SonarQube quality-gate status and new-code issues for a pull request using the local read-only `sak` CLI. Use when judging whether a PR passes code quality, when a SonarQube check failed, or when fixing Sonar findings.
allowed-tools:
  - Bash(sak:*)
  - Bash(sak report:*)
  - Bash(sak doctor:*)
  - Read
triggers:
  - check sonar quality gate
  - sonar report for this PR
  - why did sonarqube fail
  - fix sonar issues
---

# sonar-report

Run the local `sak` CLI to fetch quality-gate status and new-code issues for a
pull request. `sak` reads Sonar/GitHub tokens internally; never try to read
credentials yourself.

## Steps

1. Run:

   ```powershell
   sak report --repo <owner/name> --pr <number> --json
   ```

2. Branch on the exit code:

   - `0` — pass. Report the gate status and issue counts.
   - `1` — fail. Read `sonar.new_code_issues.items[]` (fields: `rule`,
     `severity`, `type`, `component`, `line`, `message`, and `snippet` with
     the analyzed code lines) and fix them, then re-run the command.
   - `2` — unknown. Run `sak doctor` once, report the error to the user, and
     stop. Do not treat this as a pass.

3. If `local.status` is `mismatch`, run the `git checkout` command from
   `local.hint` before editing, then re-run to get snippets.

3. If `degraded` is `true`, mention the `degraded_reason` (Community Edition
   cannot analyse pull requests, so project-wide results were used).

## Notes

- `--json` returns up to 50 issues plus totals in `by_type`.
- `--no-cache` avoids writing a dashboard snapshot.
- For a project overview without a PR, use `sak project <project-key> --json`.
