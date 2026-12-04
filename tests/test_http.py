import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from sak.http import BlockedHostError, HttpClient, HttpError


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/bad"):
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"{}")
            return
        body = json.dumps(
            {"ok": True, "auth": self.headers.get("Authorization"), "path": self.path}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def test_blocked_host_rejected():
    client = HttpClient({"sonar.internal"})
    with pytest.raises(BlockedHostError):
        client.get_text("https://example.com/api")


def test_get_json_and_bearer(server):
    client = HttpClient({"127.0.0.1"})
    payload = client.get_json(server + "/api/x", token="abc123")
    assert payload["ok"] is True
    assert payload["auth"] == "Bearer abc123"


def test_params_encoded(server):
    client = HttpClient({"127.0.0.1"})
    payload = client.get_json(server + "/api/x", params={"a": "1 2", "b": "x"})
    assert payload["path"] == "/api/x?a=1+2&b=x"


def test_http_error_status(server):
    client = HttpClient({"127.0.0.1"})
    with pytest.raises(HttpError) as excinfo:
        client.get_text(server + "/bad")
    assert excinfo.value.status == 404
