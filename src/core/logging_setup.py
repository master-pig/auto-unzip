"""界面显示原始日志，写入磁盘前替换用户主目录。"""

from __future__ import annotations

import os
import re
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
    """依次尝试指定目录、用户数据目录和程序目录。"""
    candidates: list[Path] = []
    if preferred is not None:
        candidates.append(preferred)

    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(Path(appdata) / APP_NAME / "logs")
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / APP_NAME / "logs")

    try:
        candidates.append(Path(sys.executable).resolve().parent / "logs")
    except OSError:
        pass
    return candidates


def setup_logging(
    on_line: Callable[[str], None], preferred_dir: Path | None = None
) -> Path:
    """初始化日志，返回本次的日志文件路径。"""
    global _stream, _callback, LOG_DIR

    close()
    _callback = on_line

    tried: list[str] = []
    for directory in _log_candidates(preferred_dir):
        try:
            directory.mkdir(parents=True, exist_ok=True)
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


def _redact_home(message: str) -> str:
    # Windows 异常消息可能使用转义后的反斜杠，界面仍显示原路径。
    home = str(Path.home())
    for prefix in {home, home.replace("\\", "/"), home.replace("\\", "\\\\")}:
        message = re.sub(re.escape(prefix), "%USERPROFILE%", message, flags=re.IGNORECASE)
    return message


def log(message: str) -> None:
    """写一行日志。任何异常都不向外抛。"""
    stamp = time.strftime("%H:%M:%S")
    line = f"[{stamp}] {message}"

    if _stream is not None:
        try:
            _stream.write(_redact_home(line) + "\n")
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
