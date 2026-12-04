import json

from sak import audit, config


def test_audit_is_read_only(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    data = audit.collect()
    assert data["http_methods"] == ["GET"]
    assert data["runtime_dependencies"] == []
    assert data["telemetry"] is False
    json.dumps(data)


def test_all_endpoints_are_get():
    assert all(endpoint["method"] == "GET" for endpoint in audit.ENDPOINTS)


def test_audit_hosts_follow_config(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    cfg = config.load_config()
    cfg["sonar"]["host"] = "https://sonar.internal"
    config.save_config(cfg)
    data = audit.collect()
    assert "sonar.internal" in data["allowed_hosts"]
    assert "api.github.com" in data["allowed_hosts"]
