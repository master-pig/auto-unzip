"""版本号的解析与一致性校验。

``build/version_info.txt`` 里有四份版本号，PyInstaller 分别写入：

- ``filevers=(a, b, c, d)``  → VS_FIXEDFILEINFO（属性页的「文件版本」原始值）
- ``prodvers=(a, b, c, d)``  → VS_FIXEDFILEINFO（产品版本原始值）
- ``StringStruct(u'FileVersion', u'x.y.z')``    → 属性页显示的文件版本
- ``StringStruct(u'ProductVersion', u'x.y.z')`` → 属性页显示的产品版本

这四份互不联动。只改 ``filevers`` 时 zip 名会变，但右键属性仍显示旧值。
因此构建期必须校验四者一致，不能靠人记。
"""

from __future__ import annotations

import re
import sys

_FILVERS_RE = re.compile(r"filevers=\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,")
_PRODVERS_RE = re.compile(r"prodvers=\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,")
_FILE_VERSION_STR_RE = re.compile(r"StringStruct\(u'FileVersion',\s*u'([^']*)'\)")
_PRODUCT_VERSION_STR_RE = re.compile(r"StringStruct\(u'ProductVersion',\s*u'([^']*)'\)")


def parse_version(version_text: str) -> str:
    """从 version_info.txt 内容取 filevers 前三段，如 ``1.2.3``。"""
    m = _FILVERS_RE.search(version_text)
    if not m:
        raise ValueError("无法解析 filevers，打包中止")
    return "{0}.{1}.{2}".format(*m.groups())


def check_consistent(version_text: str, version: str) -> None:
    """校验四份版本号都等于 ``version``，不一致即抛错。

    ``version`` 通常来自 :func:`parse_version`，因此这一步实际是检查
    prodvers 与两个字符串字段有没有跟着 filevers 一起改。
    """
    m = _PRODVERS_RE.search(version_text)
    if not m:
        raise ValueError("无法解析 prodvers，打包中止")
    prodvers = "{0}.{1}.{2}".format(*m.groups())
    if prodvers != version:
        raise ValueError(
            f"prodvers({prodvers}) 与 filevers({version}) 不一致，请同步修改"
        )

    for label, pattern in (
        ("FileVersion", _FILE_VERSION_STR_RE),
        ("ProductVersion", _PRODUCT_VERSION_STR_RE),
    ):
        got = pattern.search(version_text)
        if not got:
            raise ValueError(f"无法解析 {label} 字符串，打包中止")
        if got.group(1) != version:
            raise ValueError(
                f"{label} 字符串({got.group(1)}) 与 filevers({version}) 不一致，"
                f"exe 属性页会显示旧版本号"
            )


def main(argv: list[str]) -> int:
    """命令行入口：传入 version_info.txt 路径，打印版本号，不一致则非零退出。"""
    if len(argv) != 2:
        print("用法：python build/versioning.py <version_info.txt>", file=sys.stderr)
        return 2
    from pathlib import Path

    text = Path(argv[1]).read_text(encoding="utf-8")
    try:
        version = parse_version(text)
        check_consistent(text, version)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
