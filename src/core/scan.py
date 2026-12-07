"""第一层解完后，判断暂存区里的东西到底该怎么处理。

三种结果，对应三种完全不同的后续动作：

    SINGLE_LAYER    —— 一个压缩包都没有，第一层解出来的就是成品。
                       这是**正常收尾**，不是错误。
    ONE_CANDIDATE   —— 恰好一个压缩包，自动继续解第二层。
    MULTIPLE        —— 好几个压缩包，停下来让用户选（不能自作主张）。

只看暂存区**顶层**文件，不递归——内层包自己可能带着 sample.zip、附赠的
文档包之类，递归会把它们误当成候选。例外：顶层一个文件都没有、且恰好
只有一个子目录时，往里看一层（很多资源站会多套一层文件夹）。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from .magic import detect_format


class ScanDecision(Enum):
    SINGLE_LAYER = "single_layer"
    ONE_CANDIDATE = "one_candidate"
    MULTIPLE = "multiple"


@dataclass
class Candidate:
    path: Path
    fmt: str
    size: int

    @property
    def size_text(self) -> str:
        value = float(self.size)
        for unit in ("B", "KB", "MB", "GB"):
            if value < 1024 or unit == "GB":
                return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
            value /= 1024
        return f"{value:.1f} GB"


def _scan_dir(directory: Path) -> tuple[list[Candidate], int]:
    """扫描一个目录的顶层。返回 (候选列表, 顶层文件数)。"""
    candidates: list[Candidate] = []
    file_count = 0
    try:
        entries = list(directory.iterdir())
    except OSError:
        return [], 0

    for entry in entries:
        try:
            if not entry.is_file():
                continue
        except OSError:
            continue
        file_count += 1
        fmt = detect_format(entry)
        if fmt:
            candidates.append(
                Candidate(path=entry, fmt=fmt, size=entry.stat().st_size)
            )
    return candidates, file_count


def scan_candidates(staging: Path) -> list[Candidate]:
    """扫描暂存区，返回所有可识别的压缩包候选。"""
    staging = Path(staging)
    if not staging.is_dir():
        return []

    candidates, _ = _scan_dir(staging)
    if candidates:
        return candidates

    # 顶层没有候选，且恰好只有一个子目录时，才往里看一层。
    # 不递归遍历所有子目录：内层包自带的 sample.zip 之类会被误判成候选。
    try:
        subdirs = [p for p in staging.iterdir() if p.is_dir()]
    except OSError:
        return []
    if len(subdirs) == 1:
        nested, _ = _scan_dir(subdirs[0])
        return nested

    return []


def decide(candidates: list[Candidate]) -> ScanDecision:
    if not candidates:
        return ScanDecision.SINGLE_LAYER
    if len(candidates) == 1:
        return ScanDecision.ONE_CANDIDATE
    return ScanDecision.MULTIPLE
