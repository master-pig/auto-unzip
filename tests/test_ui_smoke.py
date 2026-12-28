import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from core.envfix import ensure_tcl  # noqa: E402

ensure_tcl()

pytest.importorskip("tkinter")


def _make_root():
    import tkinter as tk

    # 每次都重新确认一遍：别的测试可能动过环境变量，而 Tk 已经初始化后
    # 再改就没用了，必须在建 Tk 之前确保路径正确。
    ensure_tcl()
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"无可用显示环境：{exc}")
    root.withdraw()
    return root


def test_window_builds(tmp_path, monkeypatch):
    from core import config, logging_setup

    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setenv("APPDATA", str(tmp_path))

    from ui.window import MainWindow

    root = _make_root()
    try:
        window = MainWindow(root)
        assert str(window.start_btn["state"]) != "disabled"
        assert str(window.delete_btn["state"]) == "disabled"
        logging_setup.reset()
    finally:
        root.destroy()


def test_delete_button_locked_until_done(tmp_path, monkeypatch):
    from core import config, logging_setup

    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setenv("APPDATA", str(tmp_path))

    from ui.window import MainWindow

    root = _make_root()
    try:
        window = MainWindow(root)
        assert str(window.delete_btn["state"]) == "disabled"
        logging_setup.reset()
    finally:
        root.destroy()


def test_log_appends_to_widget(tmp_path, monkeypatch):
    from core import config, logging_setup

    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setenv("APPDATA", str(tmp_path))

    from ui.window import MainWindow

    root = _make_root()
    try:
        window = MainWindow(root)
        window._append_log("测试日志行")
        assert "测试日志行" in window.log_text.get("1.0", "end")
        logging_setup.reset()
    finally:
        root.destroy()


def test_ensure_tcl_sets_env_when_missing():
    """venv 里 tcl 路径必须能被自动补上，且不影响其它用例。"""
    import os

    from core.envfix import ensure_tcl

    saved = {k: os.environ.get(k) for k in ("TCL_LIBRARY", "TK_LIBRARY")}
    try:
        os.environ.pop("TCL_LIBRARY", None)
        os.environ.pop("TK_LIBRARY", None)

        result = ensure_tcl()
        if result:
            assert os.environ.get("TCL_LIBRARY")
            assert os.environ.get("TK_LIBRARY")
    finally:
        # 恢复，否则同一进程里后续的 UI 测试会找不到 tcl 而跳过
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        ensure_tcl()


def test_output_directory_requires_opt_in(tmp_path, monkeypatch):
    from core import config, logging_setup
    from ui.window import MainWindow

    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    root = _make_root()
    try:
        window = MainWindow(root)
        window.outdir_var.set(str(tmp_path))
        window.always_outdir_var.set(True)
        window._save_config("", "")
        assert config.load_config().default_output_dir == tmp_path
        window.always_outdir_var.set(False)
        window._save_config("", "")
        assert config.load_config().default_output_dir is None
    finally:
        logging_setup.reset()
        root.destroy()
