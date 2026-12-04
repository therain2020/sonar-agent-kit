from pathlib import Path

from sak import local


def test_find_repo_root_from_subdir(git_repo):
    root = Path(git_repo["root"])
    assert local.find_repo_root(root / "src") == root.resolve()


def test_find_repo_root_outside_repo(tmp_path):
    outside = tmp_path / "plain"
    outside.mkdir()
    assert local.find_repo_root(outside) is None


def test_checkout_matches_pr_commit(git_repo):
    checkout = local.check_report_checkout(Path(git_repo["root"]), git_repo["sha"], "feature/x")
    assert checkout.status == "match"
    assert checkout.branch == "main"
    assert checkout.hint is None


def test_checkout_mismatch_gives_switch_hint(git_repo):
    checkout = local.check_report_checkout(Path(git_repo["root"]), "deadbeef" * 5, "feature/x")
    assert checkout.status == "mismatch"
    assert "git checkout feature/x" in (checkout.hint or "")


def test_checkout_missing_repository(tmp_path):
    checkout = local.check_report_checkout(None, "abc", None)
    assert checkout.status == "missing"
    assert checkout.hint


def test_branch_checkout_validation(git_repo):
    root = Path(git_repo["root"])
    assert local.check_branch_checkout(root, "main").status == "match"
    assert local.check_branch_checkout(root, "other").status == "mismatch"
    assert local.check_branch_checkout(root, None).status == "unverified"


def test_snippet_window(git_repo):
    root = Path(git_repo["root"])
    window = local.snippet(root, "src/app.py", 5, context=2)
    assert window is not None
    assert window["from"] == 3 and window["to"] == 7
    assert window["line"] == 5
    codes = {entry["line"]: entry["code"] for entry in window["lines"]}
    assert codes[5] == "line 5 of code"


def test_snippet_guards(git_repo):
    root = Path(git_repo["root"])
    assert local.snippet(root, "src/missing.py", 3) is None
    assert local.snippet(root, "src/app.py", 9999) is None
    assert local.snippet(root, "../escape.py", 1) is None
    assert local.snippet(root, "src/app.py", None) is None
    assert local.snippet(None, "src/app.py", 1) is None
