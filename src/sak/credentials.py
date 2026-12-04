"""Token storage: Windows Credential Manager first, environment variables as fallback.

Tokens are never written to disk by this module, never returned to callers
without an explicit request, and never included in error messages.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

ENV_VARS = {"sonar": "SONAR_TOKEN", "github": "GITHUB_TOKEN"}
TARGET_PREFIX = "sak/"

_CRED_TYPE_GENERIC = 1
_CRED_PERSIST_LOCAL_MACHINE = 2
_ERROR_NOT_FOUND = 1168


class CredentialError(RuntimeError):
    pass


def mask(value: str) -> str:
    return "****" + value[-4:] if len(value) >= 8 else "****"


def clean_token(value: str) -> str:
    """Strip whitespace and a UTF-8 BOM picked up when piping tokens on Windows."""
    return value.strip().lstrip("\ufeff").strip()


def _target(name: str) -> str:
    return TARGET_PREFIX + name


_SECRET_TOOL_TIMEOUT = 10


def _run_secret_tool(args: list[str], input_text: str | None = None):
    try:
        return subprocess.run(
            ["secret-tool", *args],
            input=input_text,
            capture_output=True,
            text=True,
            timeout=_SECRET_TOOL_TIMEOUT,
        )
    except FileNotFoundError:
        raise CredentialError(
            "secret-tool is not installed; install libsecret-tools or set the "
            "SONAR_TOKEN / GITHUB_TOKEN environment variable"
        ) from None
    except (OSError, subprocess.SubprocessError) as exc:
        raise CredentialError(f"secret-tool failed: {exc}") from None


def secret_tool_lookup(name: str) -> str | None:
    try:
        proc = _run_secret_tool(["lookup", "service", "sak", "account", name])
    except CredentialError:
        return None
    if proc.returncode != 0:
        return None
    token = (proc.stdout or "").strip()
    return token or None


def secret_tool_store(name: str, value: str) -> None:
    proc = _run_secret_tool(
        ["store", f"--label={_target(name)}", "service", "sak", "account", name],
        input_text=value,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise CredentialError(
            f"secret-tool store failed: {detail or 'unknown error'}"
        )


def secret_tool_clear(name: str) -> bool:
    try:
        proc = _run_secret_tool(["clear", "service", "sak", "account", name])
    except CredentialError:
        return False
    return proc.returncode == 0


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    class _CREDENTIAL_ATTRIBUTE(ctypes.Structure):
        _fields_ = [
            ("Keyword", wintypes.LPWSTR),
            ("Flags", wintypes.DWORD),
            ("ValueSize", wintypes.DWORD),
            ("Value", ctypes.POINTER(ctypes.c_ubyte)),
        ]

    class _CREDENTIAL(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", wintypes.FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.POINTER(_CREDENTIAL_ATTRIBUTE)),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    _advapi32.CredReadW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.POINTER(_CREDENTIAL)),
    ]
    _advapi32.CredReadW.restype = wintypes.BOOL
    _advapi32.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIAL), wintypes.DWORD]
    _advapi32.CredWriteW.restype = wintypes.BOOL
    _advapi32.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    _advapi32.CredDeleteW.restype = wintypes.BOOL
    _advapi32.CredFree.argtypes = [ctypes.c_void_p]
    _advapi32.CredFree.restype = None

    def _store_get(name: str) -> str | None:
        credential = ctypes.POINTER(_CREDENTIAL)()
        ok = _advapi32.CredReadW(
            _target(name), _CRED_TYPE_GENERIC, 0, ctypes.byref(credential)
        )
        if not ok:
            error = ctypes.get_last_error()
            if error == _ERROR_NOT_FOUND:
                return None
            raise CredentialError(f"CredReadW failed with error {error}")
        try:
            blob = ctypes.string_at(
                credential.contents.CredentialBlob,
                credential.contents.CredentialBlobSize,
            )
            return blob.decode("utf-16-le")
        finally:
            _advapi32.CredFree(credential)

    def _store_set(name: str, value: str) -> None:
        blob = value.encode("utf-16-le")
        buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        credential = _CREDENTIAL()
        credential.Type = _CRED_TYPE_GENERIC
        credential.TargetName = _target(name)
        credential.CredentialBlobSize = len(blob)
        credential.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
        credential.Persist = _CRED_PERSIST_LOCAL_MACHINE
        credential.UserName = "sak"
        if not _advapi32.CredWriteW(ctypes.byref(credential), 0):
            raise CredentialError(f"CredWriteW failed with error {ctypes.get_last_error()}")

    def _store_delete(name: str) -> bool:
        if not _advapi32.CredDeleteW(_target(name), _CRED_TYPE_GENERIC, 0):
            error = ctypes.get_last_error()
            if error == _ERROR_NOT_FOUND:
                return False
            raise CredentialError(f"CredDeleteW failed with error {error}")
        return True

elif sys.platform.startswith("linux"):

    def _store_get(name: str) -> str | None:
        return secret_tool_lookup(name)

    def _store_set(name: str, value: str) -> None:
        secret_tool_store(name, value)

    def _store_delete(name: str) -> bool:
        return secret_tool_clear(name)

else:
    def _store_get(name: str) -> str | None:
        return None

    def _store_set(name: str, value: str) -> None:
        raise CredentialError(
            "no native credential store on this platform; "
            f"set the {ENV_VARS.get(name, 'token')} environment variable instead"
        )

    def _store_delete(name: str) -> bool:
        return False


def get_token(name: str) -> tuple[str | None, str]:
    """Return ``(token, source)``; source is ``credential_manager``, ``environment``, or ``""``."""
    token = _store_get(name)
    if token:
        return token, "credential_manager"
    env_var = ENV_VARS.get(name)
    if env_var:
        env_token = os.environ.get(env_var)
        if env_token:
            return env_token, "environment"
    return None, ""


def set_token(name: str, value: str) -> None:
    cleaned = clean_token(value)
    if not cleaned:
        raise CredentialError("empty token")
    _store_set(name, cleaned)


def delete_token(name: str) -> bool:
    return _store_delete(name)


AUTH_MODES = ("pat", "gh", "auto")


def resolve_github_token(mode: str = "auto") -> tuple[str | None, str]:
    """Resolve a GitHub token by mode: ``pat`` (stored/env), ``gh`` CLI, or ``auto``."""
    if mode not in AUTH_MODES:
        raise CredentialError(f"unknown github auth mode: {mode!r}")
    if mode in ("pat", "auto"):
        token, source = get_token("github")
        if token:
            return token, source
    if mode in ("gh", "auto"):
        token = _gh_token()
        if token:
            return token, "gh"
    return None, ""


def _gh_token() -> str | None:
    """Ask the local gh CLI for its token; never printed or logged."""
    if shutil.which("gh") is None:
        return None
    creationflags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    try:
        proc = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=creationflags,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    token = (proc.stdout or "").strip()
    return token if proc.returncode == 0 and token else None
