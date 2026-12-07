import shutil

from src.core.volumes import check_complete, inspect


def test_inspect_reports_three_volumes(split_archive, seven_zip):
    vs = inspect(seven_zip, split_archive)
    assert vs.expected_volumes == 3
    assert vs.total_size > 300_000
    assert vs.format_name == "7z"


def test_complete_set_passes(split_archive, seven_zip):
    ok, reason = check_complete(seven_zip, split_archive)
    assert ok is True
    assert reason == ""


def test_renamed_first_volume_detected_as_incomplete(split_archive, seven_zip, tmp_path):
    """实测过的真实陷阱：只改第一卷的名字，7z 仍报 Everything is Ok。

    这种情况下 7z 会把 .001 当成独立的单卷 Split 包，只解出一部分数据，
    退出码却是 0。必须靠 Volumes 字段拦住。
    """
    d = tmp_path / "broken"
    d.mkdir()
    shutil.copy(split_archive, d / "only.001")
    for other in split_archive.parent.glob("big.7z.0[0-9][0-9]"):
        if other.name != "big.7z.001":
            shutil.copy(other, d / other.name)

    ok, reason = check_complete(seven_zip, d / "only.001")
    assert ok is False
    assert "卷" in reason


def test_missing_last_volume_detected(split_archive, seven_zip, tmp_path):
    d = tmp_path / "missing"
    d.mkdir()
    for f in split_archive.parent.glob("big.7z.0[0-9][0-9]"):
        if not f.name.endswith(".003"):
            shutil.copy(f, d / f.name)

    ok, reason = check_complete(seven_zip, d / "big.7z.001")
    assert ok is False
    assert "卷" in reason


def test_single_file_archive_is_complete(tmp_path, seven_zip):
    """不带卷号的单个压缩包应当被判为完整，不能误报「缺少第 1 卷」。"""
    import subprocess

    work = tmp_path / "single"
    work.mkdir()
    (work / "a.txt").write_text("hello", encoding="utf-8")
    subprocess.run(
        [str(seven_zip), "a", "-t7z", "-pPw", "one.7z", "a.txt", "-y"],
        cwd=work,
        check=True,
        capture_output=True,
    )
    ok, reason = check_complete(seven_zip, work / "one.7z")
    assert ok is True, reason
