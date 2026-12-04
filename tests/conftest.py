import json
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from sak import config, credentials


def json_handler(routes, calls=None):
    """Build a request handler from ``{path: callable(query) -> (status, body[, ctype])}``."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parts = urlsplit(self.path)
            query = {key: value[0] for key, value in parse_qs(parts.query).items()}
            if calls is not None:
                calls.append((parts.path, query))
            route = routes.get(parts.path)
            if route is None:
                status, body, ctype = 404, {"error": "not found"}, "application/json"
            else:
                result = route(query)
                if len(result) == 2:
                    status, body = result
                    ctype = "application/json"
                else:
                    status, body, ctype = result
            payload = body.encode("utf-8") if isinstance(body, str) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    return Handler


@pytest.fixture
def serve():
    servers = []

    def _serve(handler_cls):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        servers.append(httpd)
        return f"http://127.0.0.1:{httpd.server_address[1]}"

    yield _serve
    for httpd in servers:
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture
def handler_factory():
    return json_handler


@pytest.fixture
def sak_env(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    monkeypatch.setenv("SONAR_TOKEN", "sonar-token-for-tests-9876")
    monkeypatch.setenv("GITHUB_TOKEN", "github-token-for-tests-5432")
    monkeypatch.setattr(credentials, "_store_get", lambda name: None)
    return tmp_path


@pytest.fixture
def git_repo(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    root = tmp_path / "repo"
    root.mkdir()

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(root), *args],
            check=True,
            capture_output=True,
            text=True,
        )

    git("init", "-q", "--initial-branch=main")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    source = root / "src"
    source.mkdir()
    (source / "app.py").write_text(
        "\n".join(f"line {number} of code" for number in range(1, 21)) + "\n",
        encoding="utf-8",
    )
    git("add", ".")
    git("commit", "-q", "-m", "init")
    sha = git("rev-parse", "HEAD").stdout.strip()
    return {"root": str(root), "sha": sha}


@pytest.fixture
def configure(sak_env):
    def _configure(sonar_host, ci_host=None, projects=None):
        cfg = config.load_config()
        cfg["sonar"]["host"] = sonar_host
        cfg["sonar"]["projects"] = {"o/r": "proj"} if projects is None else projects
        if ci_host:
            cfg["ci"]["host"] = ci_host
        config.save_config(cfg)
        return cfg

    return _configure
