import os
import sys

import pytest

from sak import credentials

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows credential manager")


def test_mask():
    assert credentials.mask("abcdefgh") == "****efgh"
    assert credentials.mask("abc") == "****"


def test_clean_token_strips_bom_and_whitespace():
    assert credentials.clean_token(chr(0xFEFF) + "squ_abc  \r\n") == "squ_abc"
    assert credentials.clean_token("  squ_abc") == "squ_abc"


def test_roundtrip_and_delete():
    name = f"unittest-{os.getpid()}"
    try:
        credentials.set_token(name, "secret-token-1234")
        token, source = credentials.get_token(name)
        assert token == "secret-token-1234"
        assert source == "credential_manager"
    finally:
        credentials.delete_token(name)
    token, source = credentials.get_token(name)
    assert token is None
    assert source == ""


def test_environment_fallback(monkeypatch):
    monkeypatch.setenv("SONAR_TOKEN", "from-env")
    token, source = credentials.get_token("sonar")
    assert source == "credential_manager" or source == "environment"
    if source == "environment":
        assert token == "from-env"
