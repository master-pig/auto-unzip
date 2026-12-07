"""程序入口。

两种运行方式都支持：
    ./.venv/Scripts/python.exe -m src.main
    ./.venv/Scripts/python.exe src/main.py
"""

from __future__ import annotations

import sys
from pathlib import Path

# 直接运行 src/main.py 时，把 src 加进 sys.path，保证 core/ui 可导入
_SRC = Path(__file__).resolve().parent
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from core.envfix import ensure_tcl  # noqa: E402

# tcl 路径必须在导入 tkinter 之前就位（venv 里尤其重要）
ensure_tcl()

from ui.window import main  # noqa: E402


if __name__ == "__main__":
    main()
