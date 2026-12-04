"""GET-only HTTP client with a fixed host allowlist.

Every outbound request in sak goes through this module. The client exposes no
way to issue a non-GET request, and rejects any host outside the allowlist.
"""

from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Mapping


class BlockedHostError(RuntimeError):
    pass


class HttpError(RuntimeError):
    def __init__(self, status: int, url: str, detail: str = "") -> None:
        self.status = status
        self.url = url
        self.detail = detail
        message = f"HTTP {status} for {url}" if status else f"request failed for {url}"
        if detail:
            message += f" ({detail})"
        super().__init__(message)


def hostname(url: str) -> str:
    return (urllib.parse.urlsplit(url).hostname or "").lower()


class HttpClient:
    def __init__(
        self,
        allowed_hosts: set[str],
        ca_bundle: str | None = None,
        timeout: float = 15.0,
    ) -> None:
        self._allowed = {host.lower() for host in allowed_hosts if host}
        self._timeout = timeout
        context = ssl.create_default_context()
        if ca_bundle:
            context.load_verify_locations(cafile=ca_bundle)
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=context),
            urllib.request.ProxyHandler(),
        )

    def get_text(
        self,
        url: str,
        params: Mapping[str, Any] | None = None,
        token: str | None = None,
        accept: str = "application/json",
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
        attempts: int = 2,
    ) -> str:
        host = hostname(url)
        if host not in self._allowed:
            raise BlockedHostError(f"host not in allowlist: {host!r}")
        if params:
            query = urllib.parse.urlencode(params)
            url = f"{url}{'&' if '?' in url else '?'}{query}"
        request_headers = {"Accept": accept, "User-Agent": "sak/0.0.1"}
        if headers:
            request_headers.update(headers)
        if token:
            request_headers["Authorization"] = f"Bearer {token}"
        last_error: HttpError | None = None
        for _ in range(max(1, attempts)):
            request = urllib.request.Request(url, headers=request_headers, method="GET")
            try:
                with self._opener.open(request, timeout=timeout or self._timeout) as response:
                    return response.read().decode("utf-8", "replace")
            except urllib.error.HTTPError as exc:
                detail = ""
                try:
                    detail = exc.read().decode("utf-8", "replace")[:300].strip()
                except Exception:
                    pass
                raise HttpError(exc.code, url, detail) from None
            except urllib.error.URLError as exc:
                last_error = HttpError(0, url, str(exc.reason))
        assert last_error is not None
        raise last_error

    def get_json(self, url: str, **kwargs: Any) -> Any:
        return json.loads(self.get_text(url, **kwargs))
