"""通过文件头魔数判断压缩格式。

刻意不看扩展名：这类「防和谐」资源站的中间包后缀经常被改成 .789、.tx、
甚至没有后缀，扩展名不可信。
"""

from __future__ import annotations

from pathlib import Path

# 每种格式的 (偏移, 魔数字节)
_SIGNATURES: list[tuple[str, int, bytes]] = [
    ("7z", 0, bytes.fromhex("377abcaf271c")),
    ("rar", 0, bytes.fromhex("526172211a070100")),  # RAR5，需先于 RAR4 判断
    ("rar", 0, bytes.fromhex("526172211a0700")),  # RAR4
    ("zip", 0, bytes.fromhex("504b0304")),  # 普通条目
    ("zip", 0, bytes.fromhex("504b0506")),  # 空归档
    ("zip", 0, bytes.fromhex("504b0708")),  # 分卷标记
    ("gzip", 0, bytes.fromhex("1f8b")),
    ("xz", 0, bytes.fromhex("fd377a585a00")),
    ("bzip2", 0, b"BZh"),
    ("tar", 257, b"ustar"),
]

# 判断最多需要读到的字节数（tar 魔数在 257，需要读够 262）
_HEAD_SIZE = 512

ARCHIVE_SUFFIX: dict[str, str] = {
    "7z": ".7z",
    "rar": ".rar",
    "zip": ".zip",
    "tar": ".tar",
    "gzip": ".gz",
    "xz": ".xz",
    "bzip2": ".bz2",
}


def detect_format(path: Path) -> str | None:
    """返回识别到的格式名；无法识别、文件不存在或读取失败时返回 None。

    不抛异常：本函数处在解压主路径上，抛异常会打断整个流程，
    而「认不出来」本身就是一种合法结果。
    """
    try:
        with open(path, "rb") as fh:
            head = fh.read(_HEAD_SIZE)
    except (OSError, ValueError):
        return None

    if not head:
        return None

    for name, offset, magic in _SIGNATURES:
        if head[offset : offset + len(magic)] == magic:
            return name
    return None
