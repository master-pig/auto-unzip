"""版本号一致性：zip 名与 exe 属性必须同源。

filevers 元组写入 VS_FIXEDFILEINFO，FileVersion 字符串写入属性页显示值，
PyInstaller 分别写入、互不联动。只改 filevers 会导致 zip 名是 9.9.9
而右键属性仍显示 1.0.0。这里锁死解析与校验逻辑。
"""

from __future__ import annotations

import pytest

from build.versioning import parse_version, check_consistent


VERSION_INFO_OK = """VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=(1, 2, 3, 0),
    prodvers=(1, 2, 3, 0),
    mask=0x3f,
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          u'080404b0',
          [StringStruct(u'FileVersion', u'1.2.3'),
           StringStruct(u'ProductVersion', u'1.2.3')])
      ]),
  ]
)
"""


def test_parse_version_reads_filevers():
    assert parse_version(VERSION_INFO_OK) == "1.2.3"


def test_parse_version_rejects_unparseable():
    with pytest.raises(ValueError, match="filevers"):
        parse_version("VSVersionInfo(ffi=FixedFileInfo(filevers=(")


def test_check_consistent_passes_when_all_match():
    check_consistent(VERSION_INFO_OK, "1.2.3")


def test_check_consistent_rejects_mismatched_string():
    """只改 filevers 而字符串留旧值，正是要拦下的情况。"""
    text = VERSION_INFO_OK.replace("u'FileVersion', u'1.2.3'", "u'FileVersion', u'1.0.0'")

    with pytest.raises(ValueError, match="FileVersion"):
        check_consistent(text, "1.2.3")


def test_check_consistent_rejects_mismatched_product_version():
    text = VERSION_INFO_OK.replace(
        "u'ProductVersion', u'1.2.3'", "u'ProductVersion', u'0.9.0'"
    )

    with pytest.raises(ValueError, match="ProductVersion"):
        check_consistent(text, "1.2.3")


def test_check_consistent_rejects_mismatched_prodvers():
    text = VERSION_INFO_OK.replace("prodvers=(1, 2, 3, 0)", "prodvers=(1, 2, 9, 0)")

    with pytest.raises(ValueError, match="prodvers"):
        check_consistent(text, "1.2.3")
