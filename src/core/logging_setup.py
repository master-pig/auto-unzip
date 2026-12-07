"""运行日志：同时写界面和落盘。

为什么必须落盘：接收方是非技术用户，出问题时没有任何控制台输出可供楼主诊断。
日志文件是他唯一能发回来的现场。

回调异常必须吞掉——UI 的 bug 不该打断正在进行的解压。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Callable, TextIO

APP_NAME = "AutoUnzip"
LOG_DIR: Path = Path(os.environ.get("APPDATA", str(Path.home()))) / APP_NAME / "logs"
MAX_LOGS = 20

_stream: TextIO | None = None
_callback: Callable[[str], None] | None = None


def _rotate_in(directory: Path) -> None:
    """只保留最近 MAX_LOGS 份日志。"""
    try:
        logs = sorted(directory.glob("run-*.log"))
    except OSError:
        return
    excess = len(logs) - (MAX_LOGS - 1)
    for old in logs[: max(0, excess)]:
        try:
            old.unlink()
        except OSError:
            pass


def _log_candidates(preferred: Path | None = None) -> list[Path]:
    """日志目录候选，按优先级。

    实测过安全软件（火绒等）会拦截未签名 exe 写入用户目录（APPDATA /
    下载目录），但允许写程序自己所在的目录。所以把程序目录也放进候选，
    并放在靠前的位置——它最不容易被拦。
    """
    candidates: list[Path] = []
    if preferred is not None:
        candidates.append(preferred)

    # 程序所在目录最可靠：安全软件通常允许程序写自己的安装位置
    try:
        candidates.append(Path(sys.executable).resolve().parent / "logs")
    except OSError:
        pass

    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(Path(appdata) / APP_NAME / "logs")
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / APP_NAME / "logs")

    return candidates


def setup_logging(
    on_line: Callable[[str], None], preferred_dir: Path | None = None
) -> Path:
    """初始化日志，返回本次的日志文件路径。

    依次尝试多个目录：APPDATA 被安全软件锁住或权限不足时（本机实测出现过），
    退到 LOCALAPPDATA，再退到程序目录，保证任何情况下都有地方落盘。
    """
    global _stream, _callback, LOG_DIR

    close()
    _callback = on_line

    tried: list[str] = []
    for directory in _log_candidates(preferred_dir):
        try:
            directory.mkdir(parents=True, exist_ok=True)
            # 先探一下是否真的可写，避免 open 成功但写入被拦
            probe = directory / ".write_test"
            probe.write_text("x", encoding="utf-8")
            probe.unlink()

            _rotate_in(directory)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            path = directory / f"run-{stamp}.log"
            _stream = open(path, "a", encoding="utf-8")

            LOG_DIR = directory
            return path
        except OSError as exc:
            tried.append(f"{directory}（{exc}）")
            _stream = None
            continue

    # 全都失败：只能内存里记，UI 仍能看到
    _stream = None
    return Path(f"unavailable：{' / '.join(tried)}")


def log(message: str) -> None:
    """写一行日志。任何异常都不向外抛。"""
    stamp = time.strftime("%H:%M:%S")
    line = f"[{stamp}] {message}"

    if _stream is not None:
        try:
            _stream.write(line + "\n")
            _stream.flush()
        except (OSError, ValueError):
            pass

    if _callback is not None:
        try:
            _callback(line)
        except Exception:  # noqa: BLE001 - UI 异常不能打断流程
            pass


def close() -> None:
    global _stream
    if _stream is not None:
        try:
            _stream.close()
        except OSError:
            pass
        _stream = None


def reset() -> None:
    """测试用：清掉全局状态。"""
    global _callback
    close()
    _callback = None
