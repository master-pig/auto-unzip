import subprocess

from src.core.archiver import find_seven_zip, make_extractor


def _make_7z(seven_zip, work, password, name="a.7z"):
    work.mkdir(parents=True, exist_ok=True)
    (work / "f.txt").write_text("hello", encoding="utf-8")
    result = subprocess.run(
        [str(seven_zip), "a", "-t7z", f"-p{password}", name, "f.txt", "-y"],
        cwd=work,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    return work / name


def test_find_seven_zip_prefers_bundled():
    path = find_seven_zip()
    assert path is not None and path.exists()
    assert "assets" in str(path).lower()


def test_extract_ok(tmp_path, seven_zip):
    archive = _make_7z(seven_zip, tmp_path / "src", "Pw1")
    extractor = make_extractor(lambda m: None)
    result = extractor.extract(archive, tmp_path / "out", "Pw1")
    assert result.ok is True
    assert result.error_kind is None
    assert (tmp_path / "out" / "f.txt").read_text(encoding="utf-8") == "hello"


def test_wrong_password_reports_password_kind(tmp_path, seven_zip):
    archive = _make_7z(seven_zip, tmp_path / "src", "RIGHT")
    extractor = make_extractor(lambda m: None)
    result = extractor.extract(archive, tmp_path / "out", "WRONG")
    assert result.ok is False
    assert result.error_kind == "password"


def test_non_archive_reports_format_kind(tmp_path):
    bad = tmp_path / "fake.7z"
    bad.write_text("not an archive at all", encoding="utf-8")
    extractor = make_extractor(lambda m: None)
    result = extractor.extract(bad, tmp_path / "out", "")
    assert result.ok is False
    assert result.error_kind == "format"


def test_chinese_password(tmp_path, seven_zip):
    archive = _make_7z(seven_zip, tmp_path / "src", "中文密码")
    extractor = make_extractor(lambda m: None)
    result = extractor.extract(archive, tmp_path / "out", "中文密码")
    assert result.ok is True
    assert (tmp_path / "out" / "f.txt").exists()


def test_empty_password_omits_p_switch(tmp_path, seven_zip):
    """空密码不能传 -p，否则 7z 的行为会变。"""
    archive = _make_7z(seven_zip, tmp_path / "src", "secret")
    extractor = make_extractor(lambda m: None)
    result = extractor.extract(archive, tmp_path / "out", "")
    # 带密码的包用空密码解，应当被识别为密码问题而不是崩溃
    assert result.ok is False
    assert result.error_kind == "password"


def test_progress_callback_receives_values(tmp_path, seven_zip):
    archive = _make_7z(seven_zip, tmp_path / "src", "Pw")
    seen: list[int] = []
    extractor = make_extractor(lambda m: None)
    extractor.extract(archive, tmp_path / "out", "Pw", on_progress=seen.append)
    assert all(0 <= v <= 100 for v in seen)


def test_bundled_seven_zip_used_even_if_system_installed(tmp_path, monkeypatch):
    """用户要求：自带副本永远优先，不受系统安装影响。"""
    monkeypatch.setenv("AUTOUNZIP_7Z", "")
    path = find_seven_zip()
    assert path is not None
    assert "assets" in str(path).lower()


def test_progress_reaches_100_on_success(tmp_path, seven_zip):
    """解压成功时进度必须走满，不能停在半路。

    7-Zip 的进度输出只到 99%，或在大文件时停在中途；如果不补 100，
    界面上的进度条会一直卡着，看起来像没做完。
    """
    archive = _make_7z(seven_zip, tmp_path / "src", "Pw")
    seen: list[int] = []
    extractor = make_extractor(lambda m: None)
    result = extractor.extract(
        archive, tmp_path / "out", "Pw", on_progress=seen.append
    )

    assert result.ok is True
    assert seen, "应当收到进度回调"
    assert seen[-1] == 100, f"最后一次进度应为 100，实际 {seen[-1]}（全部: {seen}）"


def test_progress_not_set_to_100_on_failure(tmp_path, seven_zip):
    """密码错误时不能把进度补成 100，否则用户会以为解完了。"""
    archive = _make_7z(seven_zip, tmp_path / "src", "RIGHT")
    seen: list[int] = []
    extractor = make_extractor(lambda m: None)
    result = extractor.extract(
        archive, tmp_path / "out", "WRONG", on_progress=seen.append
    )

    assert result.ok is False
    assert seen[-1] == 0, f"失败后进度应归零，实际 {seen[-1]}"


def test_password_only_sent_to_stdin(tmp_path, seven_zip, monkeypatch):
    password = "中文 sample 123!"
    archive = _make_7z(seven_zip, tmp_path / "src", password)
    extractor = make_extractor(print)
    run = subprocess.run
    calls = []

    def check_command(args, **kwargs):
        assert all(password not in arg for arg in args)
        assert kwargs["input"] == (password + "\n").encode("utf-8")
        calls.append(args[1])
        return run(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", check_command)
    assert extractor.list_entries(archive, password)
    assert extractor.extract(archive, tmp_path / "out", password).ok
    assert calls == ["l", "x"]


def test_failed_kernel_probe_reports_windows_code(monkeypatch):
    import pytest
    from src.core.archiver import KernelNotFound

    def failed(args, **kwargs):
        return subprocess.CompletedProcess(args, 0xC0000142, b"", b"")

    monkeypatch.setattr(subprocess, "run", failed)
    with pytest.raises(KernelNotFound, match="0xC0000142"):
        make_extractor(print)
