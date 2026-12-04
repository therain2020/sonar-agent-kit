# Using `sak` from an AI coding agent

`sak` is a read-only bridge from an agent's shell to SonarQube quality-gate
results and GitHub CI checks. Always call it from the shell; never attempt to
read credentials yourself.

## Primary command

```powershell
sak report --repo <owner/name> --pr <number> --json
```

The command prints one JSON document (schema `sak.report/1`) and the process
exit code is the verdict:

| Exit code | Meaning | Agent action |
|---|---|---|
| `0` | Pass — quality gate OK and no failing Sonar check | Proceed |
| `1` | Fail — quality gate `ERROR` or the Sonar CI check failed | Read `sonar.new_code_issues.items` and fix them |
| `2` | Unknown — configuration, network, or tool error, or no analysis result | Run `sak doctor`, then retry once; do not treat as pass |

`--full` only affects human-readable output. `--json` always contains every
fetched issue (up to 50). Add `--no-cache` when you do not want to write a
dashboard snapshot.

## JSON essentials

```
schema            "sak.report/1"
ci.state          success | pending | failure | unknown
ci.sonar_check_state   success | pending | failure | none
sonar.gate.status      OK | ERROR | NONE
sonar.new_code_issues.total / by_type / items[]
sonar.error       fetch error message when Sonar was unreachable
local.status      match | mismatch | missing | unverified
local.hint        what to do (e.g. "run: git checkout feature/x")
verdict           pass | fail | unknown
degraded          true when a Community-edition fallback was used
degraded_reason   human-readable explanation of the fallback
```

Issue item fields: `rule`, `severity`, `type`, `component`, `line`, `message`,
and `snippet` when `local.status == "match"`:
`{"from": 39, "to": 45, "line": 42, "lines": [{"line": 39, "code": "..."}]}`.

## Other commands

```powershell
sak project <project-key> [--branch B] [--json]   # gate, measures, unresolved count
sak issues <project-key> [--type BUG] [--severity MAJOR] [--json]
sak doctor                                        # environment diagnostics
sak audit [--json]                                # endpoints/hosts/dependencies
```

## Rules for agents

1. Do not try to read `SONAR_TOKEN`, `GITHUB_TOKEN`, or the Windows Credential
   Manager. `sak` reads them internally; your context only needs the output.
2. Do not retry `report` in a tight loop. On exit `2`, run `sak doctor` once,
   report the failure to the user, and stop.
3. Treat `degraded: true` as still valid data: Community Edition analyses the
   project rather than the branch or pull request; mention this when reporting.
4. If `local.status` is `mismatch`, **switch branches before editing**:
   run the `git checkout` command in `local.hint`, then re-run the command to
   get code snippets.
5. When exit code is `1`, fix the listed issues (each comes with a `snippet`
   of the analyzed code) and re-run `sak report`.

## CLAUDE.md snippet

```markdown
- To judge a PR's quality, run: sak report --repo <owner/name> --pr <n> --json
- Branch on the exit code: 0 pass / 1 gate failure (fix sonar.new_code_issues) / 2 tool or network error (run sak doctor first)
- Never attempt to read Sonar or GitHub tokens; the CLI manages credentials internally
```

A sample project skill lives at `.claude/skills/sonar-report/SKILL.md`.

## Dashboard

`sak serve` starts a read-only browser dashboard on `http://127.0.0.1:8765`
populated by previous `report` / `project` runs. It is for humans.
