"""build/ensure_bom.py 的行为测试。

PowerShell 5.1 按 ANSI 解析无 BOM 的脚本，中文注释会导致语法错误。
这个工具用来把「必须带 BOM」从口头约定变成可执行步骤。
"""

from __future__ import annotations

from pathlib import Path

from build.ensure_bom import ensure_bom

BOM = b"\xef\xbb\xbf"


def test_adds_bom_when_missing(tmp_path: Path):
    f = tmp_path / "x.ps1"
    f.write_bytes("# 中文注释\nWrite-Host 'ok'\n".encode("utf-8"))

    changed = ensure_bom(f)

    assert changed is True
    assert f.read_bytes().startswith(BOM)


def test_idempotent_when_bom_present(tmp_path: Path):
    f = tmp_path / "x.ps1"
    f.write_bytes(BOM + "# already\n".encode("utf-8"))

    changed = ensure_bom(f)

    assert changed is False
    assert f.read_bytes().count(BOM) == 1


def test_content_preserved_after_bom(tmp_path: Path):
    """补 BOM 不能改坏原有中文字节。"""
    body = "# 中文注释\nWrite-Host 'ok'\n".encode("utf-8")
    f = tmp_path / "x.ps1"
    f.write_bytes(body)

    ensure_bom(f)

    assert f.read_bytes() == BOM + body
