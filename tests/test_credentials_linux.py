"""Unit tests for the Linux secret-tool backend (subprocess mocked)."""

import pytest

from sak import credentials


class _Proc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


@pytest.fixture
def secret_store(monkeypatch):
    state = {"stored": {}, "calls": []}

    def fake_run(cmd, **kwargs):
        state["calls"].append((list(cmd), kwargs.get("input")))
        assert cmd[0] == "secret-tool"
        action = cmd[1]
        account = cmd[-1]
        if action == "store":
            state["stored"][account] = kwargs.get("input")
            return _Proc(0)
        if action == "lookup":
            value = state["stored"].get(account)
            if value is None:
                return _Proc(1)
            return _Proc(0, stdout=value + "\n")
        if action == "clear":
            existed = state["stored"].pop(account, None) is not None
            return _Proc(0 if existed else 1)
        raise AssertionError(f"unexpected secret-tool action: {cmd}")

    monkeypatch.setattr(credentials.subprocess, "run", fake_run)
    return state


def test_store_lookup_clear_roundtrip(secret_store):
    credentials.secret_tool_store("sonar", "squ_abc123")
    assert credentials.secret_tool_lookup("sonar") == "squ_abc123"
    store_cmd, store_input = secret_store["calls"][0]
    assert store_cmd == [
        "secret-tool",
        "store",
        "--label=sak/sonar",
        "service",
        "sak",
        "account",
        "sonar",
    ]
    assert store_input == "squ_abc123"

    assert credentials.secret_tool_clear("sonar") is True
    assert credentials.secret_tool_lookup("sonar") is None
    assert credentials.secret_tool_clear("sonar") is False


def test_lookup_without_secret_returns_none(secret_store):
    assert credentials.secret_tool_lookup("github") is None


def test_missing_secret_tool_falls_back(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("secret-tool")

    monkeypatch.setattr(credentials.subprocess, "run", missing)
    assert credentials.secret_tool_lookup("sonar") is None
    assert credentials.secret_tool_clear("sonar") is False
    with pytest.raises(credentials.CredentialError):
        credentials.secret_tool_store("sonar", "x")


def test_store_failure_surfaces_error(monkeypatch):
    def failing(cmd, **kwargs):
        return _Proc(1, stderr="cannot connect to session bus")

    monkeypatch.setattr(credentials.subprocess, "run", failing)
    with pytest.raises(credentials.CredentialError) as excinfo:
        credentials.secret_tool_store("sonar", "x")
    assert "cannot connect to session bus" in str(excinfo.value)
