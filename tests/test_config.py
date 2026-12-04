import json

from sak import config


def test_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    cfg = config.load_config()
    assert cfg["ci"]["auth"] == "auto"
    assert cfg["ci"]["sonar_check_patterns"] == ["*sonar*"]
    assert cfg["dashboard"]["port"] == 8765


def test_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    cfg = config.load_config()
    cfg["sonar"]["host"] = "https://sonar.internal"
    cfg["sonar"]["projects"] = {"owner/repo": "proj"}
    path = config.save_config(cfg)
    assert path.exists()
    loaded = config.load_config()
    assert loaded["sonar"]["host"] == "https://sonar.internal"
    assert loaded["sonar"]["projects"] == {"owner/repo": "proj"}


def test_partial_config_merges_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    path = config.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"sonar": {"host": "https://x"}}), encoding="utf-8")
    cfg = config.load_config()
    assert cfg["sonar"]["host"] == "https://x"
    assert cfg["ci"]["provider"] == "github"


def test_default_config_is_not_shared(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    first = config.load_config()
    first["sonar"]["host"] = "mutated"
    second = config.load_config()
    assert second["sonar"]["host"] == ""
