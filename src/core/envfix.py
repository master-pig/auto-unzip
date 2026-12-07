"""让 tkinter 在虚拟环境里也能找到 tcl/tk 数据文件。

本机实测：venv 里的 python.exe 无法自动定位 tcl 目录，会报

    couldn't read file ".../Python311/tcl/tk8.6/tk.tcl": no such file or directory

而同样的 Python 安装，直接用全局解释器就正常。原因是 tcl 数据在基础安装目录
里，venv 的解释器不会自动去找。

解决办法：根据 sys.base_prefix 推出 tcl 目录，设进环境变量。必须在
`import tkinter` 之前完成，所以这里提供 `ensure_tcl()`，由调用方先调它。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _candidate_tcl_roots() -> list[Path]:
    roots: list[Path] = []
    base = getattr(sys, "base_prefix", None) or getattr(sys, "prefix", None)
    if base:
        roots.append(Path(base) / "tcl")
    # 有些安装把 tcl 放在 Lib 同级
    if base:
        roots.append(Path(base) / "Lib" / "tcl")
    return roots


def ensure_tcl() -> bool:
    """确保 tkinter 能找到 tcl 资源。返回是否已就绪（尽力而为）。"""
    if sys.platform != "win32":
        return True

    if os.environ.get("TCL_LIBRARY") and os.environ.get("TK_LIBRARY"):
        return True

    for root in _candidate_tcl_roots():
        tcl_dir = root / "tcl8.6"
        tk_dir = root / "tk8.6"
        if not tcl_dir.is_dir():
            for candidate in root.glob("tcl8.*"):
                tcl_dir = candidate
                break
        if not tk_dir.is_dir():
            for candidate in root.glob("tk8.*"):
                tk_dir = candidate
                break

        if tcl_dir.is_dir() and tk_dir.is_dir():
            os.environ.setdefault("TCL_LIBRARY", str(tcl_dir))
            os.environ.setdefault("TK_LIBRARY", str(tk_dir))
            return True

    return False
