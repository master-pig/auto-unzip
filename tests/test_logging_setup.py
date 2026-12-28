from src.core import logging_setup


def test_setup_creates_file_and_calls_back(tmp_path):
    lines: list[str] = []
    path = logging_setup.setup_logging(lines.append, preferred_dir=tmp_path / "logs")

    assert path.exists()
    logging_setup.log("测试一行")

    assert any("测试一行" in line for line in lines)
    assert "测试一行" in path.read_text(encoding="utf-8")
    logging_setup.reset()


def test_setup_creates_log_dir(tmp_path):
    path = logging_setup.setup_logging(
        lambda m: None, preferred_dir=tmp_path / "deep" / "logs"
    )
    assert path.parent.is_dir()
    logging_setup.reset()


def test_rotation_keeps_at_most_20(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    for i in range(25):
        (log_dir / f"run-20260101-{i:06d}.log").write_text("x", encoding="utf-8")

    logging_setup.setup_logging(lambda m: None, preferred_dir=log_dir)

    remaining = list(log_dir.glob("run-*.log"))
    assert len(remaining) <= 20
    logging_setup.reset()


def test_callback_exception_does_not_break_logging(tmp_path):
    """UI 回调抛异常不能打断解压流程。"""
    path = logging_setup.setup_logging(
        lambda m: (_ for _ in ()).throw(RuntimeError("ui bug")),
        preferred_dir=tmp_path / "logs",
    )
    logging_setup.log("仍然要写进文件")
    assert "仍然要写进文件" in path.read_text(encoding="utf-8")
    logging_setup.reset()


def test_log_before_setup_does_not_crash():
    logging_setup.reset()
    logging_setup.log("没有初始化时也不该炸")


def test_falls_back_when_first_dir_unwritable(tmp_path):
    """首选目录不可写时要退回备用目录，而不是直接放弃。

    本机实测过 APPDATA 被安全软件锁住、导致日志完全写不成的情况。
    """
    # 用一个必然失败的「目录」：已存在的文件不能当目录 mkdir
    blocker = tmp_path / "blocker"
    blocker.write_text("我是文件，不是目录", encoding="utf-8")

    path = logging_setup.setup_logging(
        lambda m: None, preferred_dir=blocker / "logs"
    )
    # 首选失败后应该落到别处，而不是返回 unavailable
    assert not str(path).startswith("unavailable"), f"全部目录都失败了: {path}"
    logging_setup.reset()


def test_disk_log_hides_home_but_ui_keeps_path(tmp_path):
    from pathlib import Path

    lines = []
    path = logging_setup.setup_logging(lines.append, preferred_dir=tmp_path)
    try:
        message = str(Path.home() / "archive.zip")
        logging_setup.log(message)
        assert message in lines[-1]
        saved = path.read_text(encoding="utf-8")
        assert str(Path.home()) not in saved
        assert "%USERPROFILE%" in saved
    finally:
        logging_setup.reset()
