"""Local git checkout validation and issue code context.

Issue data from Sonar only says "component:line". To show what the code
actually looks like, read it from the local git working copy - no new network
endpoint is added. Each report validates that the checkout matches what Sonar
analyzed and tells the agent to switch branches/commits when it does not.

The history database stays metadata-only except for these bounded snippets
(``snippet_context`` lines around an issue), per plan decision D11.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

GIT_TIMEOUT = 10
MAX_LINE_LENGTH = 200

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


class LocalRepoError(RuntimeError):
    pass


@dataclass(frozen=True)
class Checkout:
    status: str  # match | mismatch | missing | unverified
    root: str | None = None
    branch: str | None = None
    commit: str | None = None
    expected_commit: str | None = None
    expected_branch: str | None = None
    hint: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        return {
            "status": self.status,
            "root": self.root,
            "branch": self.branch,
            "commit": self.commit,
            "expected_commit": self.expected_commit,
            "expected_branch": self.expected_branch,
            "hint": self.hint,
        }


def find_repo_root(start: str | Path | None = None) -> Path | None:
    current = Path(start or Path.cwd()).resolve()
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _git(root: Path, *args: str) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT,
            creationflags=_CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise LocalRepoError(f"git failed: {exc}") from None
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise LocalRepoError(detail or f"git {' '.join(args)} failed")
    return proc.stdout.strip()


def _inspect(root: Path) -> tuple[str | None, str]:
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    commit = _git(root, "rev-parse", "HEAD")
    return (branch if branch and branch != "HEAD" else None), commit


def check_report_checkout(
    root: Path | None, expected_commit: str, expected_branch: str | None
) -> Checkout:
    """Validate the local checkout against the commit Sonar analyzed for a PR."""
    if root is None:
        return Checkout(
            status="missing",
            expected_commit=expected_commit,
            expected_branch=expected_branch,
            hint=(
                "local repository not found; run sak inside the repository "
                "working copy, pass --repo-path, or set ci.local_repos"
            ),
        )
    try:
        branch, commit = _inspect(root)
    except LocalRepoError as exc:
        return Checkout(
            status="missing",
            root=str(root),
            expected_commit=expected_commit,
            expected_branch=expected_branch,
            hint=f"local repository could not be inspected: {exc}",
        )
    if commit == expected_commit:
        return Checkout(
            status="match",
            root=str(root),
            branch=branch,
            commit=commit,
            expected_commit=expected_commit,
            expected_branch=expected_branch,
        )
    target = expected_branch or expected_commit[:12]
    return Checkout(
        status="mismatch",
        root=str(root),
        branch=branch,
        commit=commit,
        expected_commit=expected_commit,
        expected_branch=expected_branch,
        hint=(
            f"local HEAD {commit[:12]} does not match the analyzed commit "
            f"{expected_commit[:12]}; run: git checkout {target}"
        ),
    )


def check_branch_checkout(root: Path | None, expected_branch: str | None) -> Checkout:
    """Validate the local branch for project/issue queries."""
    if root is None:
        return Checkout(
            status="missing",
            expected_branch=expected_branch,
            hint=(
                "local repository not found; run sak inside the repository "
                "working copy, pass --repo-path, or set ci.local_repos"
            ),
        )
    try:
        branch, commit = _inspect(root)
    except LocalRepoError as exc:
        return Checkout(
            status="missing",
            root=str(root),
            expected_branch=expected_branch,
            hint=f"local repository could not be inspected: {exc}",
        )
    if expected_branch is None:
        return Checkout(
            status="unverified",
            root=str(root),
            branch=branch,
            commit=commit,
            hint="no --branch given; pass --branch to verify the local checkout",
        )
    if branch == expected_branch:
        return Checkout(
            status="match",
            root=str(root),
            branch=branch,
            commit=commit,
            expected_branch=expected_branch,
        )
    return Checkout(
        status="mismatch",
        root=str(root),
        branch=branch,
        commit=commit,
        expected_branch=expected_branch,
        hint=(
            f"current branch {branch or 'detached HEAD'} does not match "
            f"{expected_branch}; run: git checkout {expected_branch}"
        ),
    )


def snippet(
    root: Path | None, component: str, line: int | str | None, context: int = 3
) -> dict[str, object] | None:
    """Return a bounded code window around ``line`` from the working copy."""
    if root is None or not component:
        return None
    try:
        target_line = int(line) if line is not None else 0
    except (TypeError, ValueError):
        return None
    if target_line < 1:
        return None
    rel = Path(*[part for part in component.split("/") if part])
    if rel.is_absolute() or ".." in rel.parts:
        return None
    root_resolved = root.resolve()
    path = (root_resolved / rel).resolve()
    try:
        path.relative_to(root_resolved)
    except ValueError:
        return None
    if not path.is_file():
        return None
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    if target_line > len(content):
        return None
    start = max(1, target_line - max(0, context))
    end = min(len(content), target_line + max(0, context))
    return {
        "from": start,
        "to": end,
        "line": target_line,
        "lines": [
            {"line": number, "code": content[number - 1][:MAX_LINE_LENGTH]}
            for number in range(start, end + 1)
        ],
    }
