"""验证打包产物的 Tcl 环境可用。

裁剪 Tcl/Tk 资源时最容易出的一类问题：文件按名字还在，但支撑功能
的模块被删掉了。例如裁掉 tcl8/8.5/msgcat-1.6.1.tm 之后，
``clock format`` 会因为找不到 msgcat 而失败——四个 tzdata 文件仍在，
时区格式化却已经死了。

每个用例起一个独立子进程探测，原因有二：
1. 同一进程里反复创建/销毁 Tk 会破坏 Tcl 状态，后续实例报
   invalid command name "tcl_findLibrary"，那测的是 tkinter 的
   进程内复用限制，不是打包产物；
2. 子进程更接近用户实际启动 exe 的情形：干净进程 + 打包目录。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
PKG_INTERNAL = REPO / "build" / "stage" / "AutoUnzip" / "_internal"


def _packaged_ready() -> bool:
    return (PKG_INTERNAL / "_tcl_data" / "init.tcl").exists() and (
        PKG_INTERNAL / "tcl86t.dll"
    ).exists()


pytestmark = pytest.mark.skipif(
    not _packaged_ready(), reason="打包产物不存在，先跑 build/build.ps1"
)

_PROBE = r"""
import os, sys, tkinter
base = r"{base}"
os.environ["TCL_LIBRARY"] = os.path.join(base, "_tcl_data")
os.environ["TK_LIBRARY"] = os.path.join(base, "_tk_data")
root = tkinter.Tk()
root.withdraw()
assert "_tcl_data" in root.tk.eval("set auto_path"), "not using packaged tcl"
try:
{body}
finally:
    root.destroy()
"""


def _probe(body: str) -> subprocess.CompletedProcess:
    """在独立进程里跑一段 Tcl 探测代码，body 用 root 访问解释器。"""
    script = _PROBE.format(base=str(PKG_INTERNAL), body=body)
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


def test_msgcat_package_available():
    """msgcat 是 clock format 与界面本地化的共同依赖。"""
    r = _probe('    print(root.tk.eval("package require msgcat"))')

    assert r.returncode == 0, f"stderr: {r.stderr}"
    assert r.stdout.strip().startswith("1.6"), r.stdout


def test_clock_format_with_timezone():
    """时区格式化可用；这是 tzdata 保留项存在的意义。"""
    r = _probe(
        '    print(root.tk.eval('
        '"clock format 1700000000 -timezone :Asia/Shanghai"))'
    )

    assert r.returncode == 0, f"stderr: {r.stderr}"
    assert "2023" in r.stdout, r.stdout


def test_clock_without_timezone_still_works():
    """不带 -timezone 的基本格式化不受影响。"""
    r = _probe('    print(root.tk.eval("clock format 1700000000"))')

    assert r.returncode == 0, f"stderr: {r.stderr}"
    assert "2023" in r.stdout, r.stdout


def test_message_files_present():
    """中英文消息包被保留（_tcl_data 下英文只有 en_* 变体，en.msg 在 _tk_data）。"""
    tcl_msgs = PKG_INTERNAL / "_tcl_data" / "msgs"
    tk_msgs = PKG_INTERNAL / "_tk_data" / "msgs"

    assert (tcl_msgs / "zh_cn.msg").exists()
    assert (tcl_msgs / "en_gb.msg").exists()
    assert (tk_msgs / "en.msg").exists()
