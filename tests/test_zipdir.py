"""build/zipdir.py 的行为测试。

重点是分隔符：PowerShell 5.1 的 Compress-Archive 会写出反斜杠条目名，
不符合 ZIP 规范，第三方解压工具会把整包平铺。这里锁死规范行为。
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from build.zipdir import make_zip


def _raw_entry_names(zip_path: Path) -> list[bytes]:
    """直接读中央目录的原始字节，绕过任何库的规范化。"""
    data = zip_path.read_bytes()
    names: list[bytes] = []
    i = data.find(b"PK\x01\x02")
    while i != -1:
        nlen = int.from_bytes(data[i + 28 : i + 30], "little")
        names.append(data[i + 46 : i + 46 + nlen])
        i = data.find(b"PK\x01\x02", i + 46 + nlen)
    return names


@pytest.fixture
def staged(tmp_path: Path) -> Path:
    """造一个和打包产物同构的目录：AutoUnzip/{exe, README.md, _internal/}"""
    root = tmp_path / "stage" / "AutoUnzip"
    (root / "_internal" / "tcl8" / "8.6").mkdir(parents=True)
    (root / "AutoUnzip.exe").write_bytes(b"MZ" + b"\0" * 1024)
    (root / "README.md").write_text("# readme", encoding="utf-8")
    (root / "_internal" / "7z.exe").write_bytes(b"MZ" + b"\0" * 64)
    (root / "_internal" / "tcl8" / "8.6" / "init.tcl").write_text("# tcl", encoding="utf-8")
    return root


def test_keeps_single_top_level_directory(staged: Path, tmp_path: Path):
    """解压后应只有一层 AutoUnzip/，不是 AutoUnzip/AutoUnzip/。"""
    out = make_zip(staged, tmp_path / "out.zip")

    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()

    assert all(n.startswith("AutoUnzip/") for n in names)
    assert "AutoUnzip/AutoUnzip.exe" in names
    assert not any(n.startswith("AutoUnzip/AutoUnzip/") for n in names)


def test_entry_names_use_forward_slash(staged: Path, tmp_path: Path):
    """条目名必须是 /，反斜杠会让第三方解压工具把整包平铺。"""
    out = make_zip(staged, tmp_path / "out.zip")

    raw = _raw_entry_names(out)

    assert raw, "没有读到任何条目"
    assert not any(b"\\" in n for n in raw), f"条目名含反斜杠：{raw}"
    assert b"AutoUnzip/_internal/7z.exe" in raw


def test_nested_depth_preserved(staged: Path, tmp_path: Path):
    """多级子目录不能被压平。"""
    out = make_zip(staged, tmp_path / "out.zip")

    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()

    assert "AutoUnzip/_internal/tcl8/8.6/init.tcl" in names


def test_missing_source_raises(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        make_zip(tmp_path / "nope", tmp_path / "out.zip")


def test_overwrites_existing_zip(staged: Path, tmp_path: Path):
    """重复打包不应残留上一次的旧条目。"""
    out = tmp_path / "out.zip"
    out.write_bytes(b"stale garbage")

    make_zip(staged, out)

    with zipfile.ZipFile(out) as zf:
        assert "AutoUnzip/AutoUnzip.exe" in zf.namelist()


def test_release_excludes_local_data(staged, tmp_path):
    for name in ["logs/run.log", "debug.log", "config.json", ".autounzip_staging_42/data.txt"]:
        path = staged / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("private")

    with zipfile.ZipFile(make_zip(staged, tmp_path / "out.zip")) as archive:
        assert all(b"private" not in archive.read(name) for name in archive.namelist())
