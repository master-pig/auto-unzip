"""压缩包解压内核：调用内置的 7z.exe。

设计要点：

1. **自带副本永远优先**（用户明确要求）。不管系统有没有装 7-Zip，跑的都是
   同一个二进制、同一个版本，行为可复现。探测顺序：
       环境变量 AUTOUNZIP_7Z → 自带 assets/7z.exe → 系统安装

2. **错误分类**。7z 在「密码错」和「不是压缩包」时都返回 exit code 2，
   必须靠输出文本区分，否则用户会反复试密码却不知道是文件坏了：
       密码错   → "Wrong password?" / "Headers Error" / "Data Error in encrypted file"
       非压缩包 → "Is not archive" / "Cannot open the file as [...] archive"

3. 密码通过标准输入传递，避免在命令行中暴露。

4. **中文不乱码**。参数用 list 传给 CreateProcessW，输出加 `-sccUTF-8`。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

ProgressCallback = Callable[[int], None]
LogCallback = Callable[[str], None]

_ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"

_PROGRESS = re.compile(r"(\d{1,3})%")

# 密码相关的失败标志
_PASSWORD_MARKERS = (
    "Wrong password",
    "Data Error in encrypted file",
    "Headers Error",
    "Can't open as archive",
    "CRC Failed",
)

# 根本不是压缩包的标志
_FORMAT_MARKERS = (
    "Is not archive",
    "Cannot open the file as",
    "Can not open the file as",
)

_INCOMPLETE_MARKERS = (
    "Unexpected end of archive",
    "Missing volume",
    "There are data after the end of archive",
)


@dataclass
class ExtractResult:
    ok: bool
    returncode: int
    stdout: str = ""
    stderr: str = ""
    error_kind: str | None = None  # password / format / incomplete / other
    error_detail: str = ""

    @property
    def combined(self) -> str:
        return f"{self.stdout}\n{self.stderr}"


class KernelNotFound(Exception):
    """找不到可用的 7-Zip 内核。"""


class Extractor(Protocol):
    name: str

    def extract(
        self,
        archive: Path,
        outdir: Path,
        password: str,
        on_progress: ProgressCallback | None = None,
    ) -> ExtractResult: ...

    def list_entries(self, archive: Path, password: str) -> list[tuple[str, int]]: ...


def _candidate_paths() -> list[Path]:
    """按优先级列出 7z.exe 的候选位置。"""
    candidates: list[Path] = []

    override = os.environ.get("AUTOUNZIP_7Z", "").strip()
    if override:
        candidates.append(Path(override))

    # 自带的副本永远优先
    bundled = _ASSETS_DIR / "7z.exe"
    candidates.append(bundled)

    # PyInstaller onedir 布局：exe 在根目录，二进制在 _internal/
    if getattr(sys, "_MEIPASS", None):
        candidates.append(Path(sys._MEIPASS) / "7z.exe")

    # 系统安装
    for base in (
        r"C:\Program Files\7-Zip",
        r"C:\Program Files (x86)\7-Zip",
    ):
        candidates.append(Path(base) / "7z.exe")

    # PATH
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if "7-zip" in entry.lower() or "7zip" in entry.lower():
            candidates.append(Path(entry) / "7z.exe")

    return candidates


def find_seven_zip() -> Path | None:
    """返回可用的 7z.exe 路径，找不到返回 None。"""
    for candidate in _candidate_paths():
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _parse_entries(text: str) -> list[tuple[str, int]]:
    """从 `7z l -slt` 输出里提取文件条目。

    输出结构（分卷包）：

        Path = xxx.7z.001        <- 第 1 段：分卷容器元信息
        Type = Split
        Volumes = 2
        ----
        Path = xxx.7z            <- 第 2 段：容器里的归档
        Size = 2037747362
        ----
        Path = 视频.mp4           <- 第 3 段开始：真正的文件条目
        Size = 1713639427
        Attributes = A
        ----------
        Path = 另一个.mp4
        Size = 324107628

    需要用 `----------`（长分隔线）把条目区和头部元信息区分开，
    否则会把容器路径当成文件。
    """
    entries: list[tuple[str, int]] = []
    blocks: list[dict[str, str]] = []
    current: dict[str, str] = {}

    def flush() -> None:
        nonlocal current
        if current:
            blocks.append(current)
            current = {}

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("---"):
            flush()
            continue
        if " = " in stripped:
            key, _, value = stripped.partition(" = ")
            key = key.strip()
            # 新的 Path 意味着上一个条目结束。7z 在文件条目之间**不加分隔线**，
            # 只靠重复的 Path 字段分界，所以必须在这里切块。
            if key == "Path":
                flush()
            current[key] = value.strip()

    flush()

    # 关键：前面几段是容器元信息（分卷容器、内层归档），不是文件条目。
    # 判据——真正的文件条目一定带 Attributes（A 表示普通文件）。
    # 容器段只有 Path/Size/Type，没有 Attributes。
    seen: set[str] = set()
    for block in blocks:
        path = block.get("Path")
        size = block.get("Size")
        attrs = block.get("Attributes")

        if not path or size is None or attrs is None:
            continue
        if "D" in attrs:  # 目录
            continue

        key = path.replace("\\", "/")
        if key in seen:
            continue
        seen.add(key)

        try:
            entries.append((path, int(size.replace(",", ""))))
        except ValueError:
            continue

    return entries


def _classify(returncode: int, text: str) -> tuple[str | None, str]:
    """把 7z 的输出翻译成错误类别 + 用户能看懂的说明。"""
    if returncode == 0:
        return None, ""

    for marker in _INCOMPLETE_MARKERS:
        if marker in text:
            return "incomplete", "分卷不完整或文件被截断"

    for marker in _FORMAT_MARKERS:
        if marker in text:
            return "format", "这不是一个可识别的压缩包，或者文件已损坏"

    for marker in _PASSWORD_MARKERS:
        if marker in text:
            return "password", "密码错误"

    if returncode == 2:
        return "other", "解压失败（7-Zip 返回 2）"
    return "other", f"解压失败（7-Zip 返回 {returncode}）"


def _run_7z(exe: Path, args: list[str], password: str) -> subprocess.CompletedProcess:
    """7-Zip 按行读取密码。空密码也发送换行，避免等待控制台输入。"""
    if "\n" in password or "\r" in password:
        raise ValueError("密码不能包含换行符")
    return subprocess.run(
        [str(exe), *args, "-sccUTF-8"],
        input=(password + "\n").encode("utf-8"),
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def run_listing(exe: Path, archive: Path, password: str) -> tuple[int, str]:
    """分卷检查和文件清单共用同一套列表参数及编码。"""
    try:
        result = _run_7z(exe, ["l", "-slt", str(archive)], password)
    except OSError as exc:
        return -1, str(exc)
    return result.returncode, (result.stdout + result.stderr).decode("utf-8", "replace")


class SevenZipExtractor:
    name = "7z.exe"

    def __init__(self, exe: Path) -> None:
        self.exe = Path(exe)

    def extract(
        self,
        archive: Path,
        outdir: Path,
        password: str,
        on_progress: ProgressCallback | None = None,
    ) -> ExtractResult:
        outdir = Path(outdir)
        try:
            outdir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return ExtractResult(
                ok=False,
                returncode=-1,
                error_kind="permission",
                error_detail=f"无法创建输出目录 {outdir}：{exc}",
            )

        args = ["x", str(archive), f"-o{outdir}", "-y", "-bsp1", "-bse1"]
        try:
            process = _run_7z(self.exe, args, password)
        except OSError as exc:
            return ExtractResult(
                ok=False,
                returncode=-1,
                error_kind="other",
                error_detail=f"无法启动 7-Zip：{exc}",
            )

        stdout = process.stdout.decode("utf-8", "replace")
        stderr = process.stderr.decode("utf-8", "replace")

        if on_progress:
            for match in _PROGRESS.finditer(stdout):
                try:
                    on_progress(int(match.group(1)))
                except Exception:
                    pass

        error_kind, detail = _classify(process.returncode, stdout + stderr)

        # 7-Zip 的进度输出只到 99%（或直接停在中途），解压成功后不会补一个
        # 100%。这里在确认成功时显式补上，否则进度条会停在半路。
        #
        # 失败时反过来要归零：解压错误时 7z 的输出里**可能已经出现过 100%**
        # （它先跑到 100 再校验头/密码失败），留着会让界面显示「100% 却失败」
        # 这种自相矛盾的状态。
        if on_progress:
            try:
                on_progress(100 if process.returncode == 0 else 0)
            except Exception:
                pass

        return ExtractResult(
            ok=process.returncode == 0,
            returncode=process.returncode,
            stdout=stdout,
            stderr=stderr,
            error_kind=error_kind,
            error_detail=detail,
        )

    def list_entries(self, archive: Path, password: str) -> list[tuple[str, int]]:
        """读出归档里所有文件的 (相对路径, 大小)。

        为什么需要这个：判断「本次解压出了几个文件」不能靠对比解压前后的
        文件系统——同名文件被覆盖时，内容、大小、时间都可能一模一样，看不出
        变化。直接读归档清单才是准确答案。
        """
        code, text = run_listing(self.exe, archive, password)
        return _parse_entries(text) if code == 0 else []


def make_extractor(log: LogCallback) -> Extractor:
    """探测 7-Zip 和实际可用的格式库。"""
    exe = find_seven_zip()
    if exe is None:
        raise KernelNotFound(
            "找不到 7z.exe。\n\n"
            "程序依赖内置的 7-Zip 解压，它通常位于程序目录的 _internal 文件夹里。\n"
            "请检查：\n"
            "  • _internal\\7z.exe 和 _internal\\7z.dll 是否还在\n"
            "  • 是否被安全软件隔离（查看杀软隔离区并恢复）\n"
            "  • 解压安装包时是否漏掉了 _internal 文件夹"
        )

    try:
        probe = subprocess.run(
            [str(exe), "i", "-sccUTF-8"],
            capture_output=True,
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise KernelNotFound(f"无法启动 7-Zip（{exe}）：{exc}") from exc

    if probe.returncode != 0:
        code = probe.returncode & 0xFFFFFFFF
        detail = probe.stderr.decode("utf-8", "replace").strip()
        if code == 0xC0000142:
            detail = "Windows 报告 DLL 初始化失败，请检查运行环境及程序目录的权限。"
        raise KernelNotFound(f"7-Zip 启动失败（0x{code:08X}）\n{exe}\n{detail}")
    if not exe.with_name("7z.dll").is_file() and exe.name.lower() == "7z.exe":
        raise KernelNotFound(f"缺少解压组件：{exe.with_name('7z.dll')}")

    version_line = probe.stdout.decode("utf-8", "replace").splitlines()
    version = next((ln.strip() for ln in version_line if "7-Zip" in ln), "")
    log(f"使用解压内核：{exe}")
    if version:
        log(f"  版本：{version}")
    return SevenZipExtractor(exe)
