from src.core import config


def test_dpapi_roundtrip():
    blob = config.protect("TestPassword")
    assert blob != "TestPassword"
    assert config.unprotect(blob) == "TestPassword"


def test_dpapi_roundtrip_chinese():
    blob = config.protect("中文密码123")
    assert config.unprotect(blob) == "中文密码123"


def test_dpapi_different_each_time():
    """DPAPI 每次加密结果不同（含随机盐），但都能解回原文。"""
    a = config.protect("same")
    b = config.protect("same")
    assert a != b
    assert config.unprotect(a) == config.unprotect(b) == "same"


def test_unprotect_garbage_returns_none():
    assert config.unprotect("not-a-valid-blob") is None


def test_unprotect_empty_returns_none():
    assert config.unprotect("") is None


def test_config_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    cfg = config.Config(default_output_dir=tmp_path / "out", remember_password=True)
    config.save_config(cfg)

    loaded = config.load_config()
    assert loaded.default_output_dir == tmp_path / "out"
    assert loaded.remember_password is True


def test_missing_config_returns_defaults(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "nope.json")
    cfg = config.load_config()
    assert cfg.remember_password is False
    assert cfg.default_output_dir is None


def test_corrupt_config_returns_defaults(tmp_path, monkeypatch):
    """配置文件坏了不能让程序打不开。"""
    p = tmp_path / "config.json"
    p.write_text("{ this is not json", encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_PATH", p)
    cfg = config.load_config()
    assert cfg.remember_password is False


def test_password_roundtrip_through_config(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    cfg = config.Config(remember_password=True)
    config.save_config(cfg, password_1="TestPassword", password_2="第二层")

    loaded = config.load_config()
    pw1, pw2 = config.load_passwords(loaded)
    assert pw1 == "TestPassword"
    assert pw2 == "第二层"


def test_passwords_not_stored_when_not_remembered(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    cfg = config.Config(remember_password=False)
    config.save_config(cfg, password_1="secret", password_2="oops")

    raw = (tmp_path / "config.json").read_text(encoding="utf-8")
    assert "secret" not in raw
    assert "oops" not in raw

    loaded = config.load_config()
    pw1, pw2 = config.load_passwords(loaded)
    assert pw1 == "" and pw2 == ""


def test_wrong_config_types_are_ignored(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text('{"default_output_dir": 123, "remember_password": "false"}')
    monkeypatch.setattr(config, "CONFIG_PATH", path)
    loaded = config.load_config()
    assert loaded.default_output_dir is None
    assert not loaded.remember_password
