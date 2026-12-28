"""确保 build/build.ps1 带 UTF-8 BOM。

PowerShell 5.1 在没有 BOM 时按系统 ANSI 代码页解析脚本文件。脚本里的中文
注释和字符串会被按 cp936 解码成乱码，进而破坏语法（表现为
Unexpected token '澶у皬锛歿0:N1' 这类错误）。

多数编辑器保存时不写 BOM，所以把这一步做成可重复执行的工具，
在打包前跑一遍，不依赖编辑器行为。

用法：
    python build/ensure_bom.py [文件...]      # 默认检查 build/build.ps1
"""

from __future__ import annotations

import sys
from pathlib import Path

BOM = b"\xef\xbb\xbf"
DEFAULT_TARGET = Path(__file__).resolve().parent / "build.ps1"


def ensure_bom(path: Path) -> bool:
    """给文件补 BOM。返回是否发生了修改。"""
    data = path.read_bytes()
    if data.startswith(BOM):
        return False
    path.write_bytes(BOM + data)
    return True


def main(argv: list[str]) -> int:
    targets = [Path(p) for p in argv[1:]] or [DEFAULT_TARGET]
    changed = 0
    for path in targets:
        if not path.is_file():
            print(f"文件不存在：{path}", file=sys.stderr)
            return 1
        if ensure_bom(path):
            print(f"已补 BOM：{path}")
            changed += 1
    if not changed:
        print("BOM 均已存在")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
