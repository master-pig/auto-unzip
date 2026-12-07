"""分卷组的发现与完整性校验。

第一部分：发现
    用户只需要选一个文件（通常是 .001），这里负责把同一组的其余分卷找齐。
    支持三种常见命名：
        xxx.7z.001 / xxx.7z.002 / ...      (7-Zip 默认)
        xxx.001 / xxx.002 / ...            (剥掉了格式前缀)
        xxx.part1.rar / xxx.part2.rar      (WinRAR)
    不支持跨目录：分卷必须放在同一个文件夹里。

第二部分：完整性校验（本工具最重要的一道防线）
    本机实测（7-Zip 26.06 x64）：把 big.7z.001 单独改名成 only.001，
    其余卷仍叫 big.7z.002/.003，`7z x only.001` 会返回 **exit code 0 并打印
    "Everything is Ok"**，但实际上只解出 102400/300000 字节，解出来的文件名
    还变成了 "only"。

    也就是说：只看退出码和成功输出，会误报成功，用户拿到截断的坏文件。

    `7z l -slt` 的头部字段是可靠判据：

        完整 3 卷组:  Type = Split / Volumes = 3 / Total Physical Size = 300186
                      （后面还会出现第二段 Type = 7z，说明成功打开了内层归档）
        残缺组:       Type = Split / Volumes = 1 / Total Physical Size = 102400
                      （没有第二段，只有一条分隔线就结束）
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

# ---------------------------------------------------------------- 发现

# xxx.001 —— 末尾是纯数字卷号
_PLAIN_VOLUME = re.compile(r"^(?P<base>.+)\.(?P<num>\d{1,4})$")
# xxx.part01.rar / xxx.part1.rar
_PART_VOLUME = re.compile(r"^(?P<base>.+\.part)(?P<num>\d{1,3})\.(?P<ext>.+)$")


def _probe_group(directory: Path, stem: str, suffix: str, width: int) -> list[Path]:
    """从卷号 1 开始向后探测，直到断档。"""
    found: list[Path] = []
    n = 1
    while True:
        num = f"{n:0{width}d}" if width else str(n)
        candidate = directory / f"{stem}{num}{suffix}"
        if candidate.is_file():
            found.append(candidate)
            n += 1
        else:
            break
    return found


def discover(path: Path) -> list[Path]:
    """返回该文件所属的完整分卷组（按卷号升序）。

    - 不带卷号的单文件包，返回 `[path]`
    - 路径不存在，返回 `[]`
    - 卷号断档时，返回断档之前找到的部分（完整性由 check_complete 判定）
    """
    path = Path(path)
    if not path.is_file():
        return []

    name = path.name
    directory = path.parent

    # 形式一：xxx.part1.rar
    m = _PART_VOLUME.match(name)
    if m:
        base = m.group("base")
        ext = m.group("ext")
        width = len(m.group("num"))
        return _probe_group(directory, base, f".{ext}", width) or [path]

    # 形式二：xxx.001
    m = _PLAIN_VOLUME.match(name)
    if m:
        base = m.group("base")
        width = len(m.group("num"))
        return _probe_group(directory, f"{base}.", "", width) or [path]

    # 形式三：没有卷号，当成单文件包
    return [path]


# ---------------------------------------------------------------- 完整性

# 只匹配 "Key = Value" 形式的头部字段
_FIELD = re.compile(r"^(?P<key>[A-Za-z][A-Za-z ]*?)\s*=\s*(?P<value>.*)$")


@dataclass
class VolumeSet:
    files: list[Path]
    expected_volumes: int
    total_size: int
    format_name: str
    # 7z 是否成功打开了内层真实归档（完整组会多出一段 Type = 7z）
    inner_opened: bool = False


@dataclass
class _Header:
    type: str | None = None
    volumes: int | None = None
    physical_size: int | None = None
    total_physical_size: int | None = None
    inner_type: str | None = None


def _run_listing(seven_zip: Path, archive: Path, password: str = "") -> tuple[int, str]:
    """运行 `7z l -slt` 读取元信息。

    **必须传密码**：压缩包可能启用了「加密文件名」（7z 的 -mhe=on），
    此时连列目录都需要密码。不传的话 7z 会弹出
    `Enter password (will not be echoed):` 等待输入，在无控制台环境里
    直接卡死（实测用户真实包就是这样失败的）。

    即使密码为空也要显式传 `-p`，否则同样会触发交互提示。
    """
    try:
        result = subprocess.run(
            [str(seven_zip), "l", "-slt", f"-p{password}", str(archive)],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        return -1, f"{exc}"
    out = result.stdout.decode("utf-8", "replace")
    err = result.stderr.decode("utf-8", "replace")
    return result.returncode, out + err


def _to_int(value: str | None) -> int | None:
    if value is None:
        return None
    digits = re.sub(r"[^0-9]", "", value)
    return int(digits) if digits else None


def _parse_header(text: str) -> _Header:
    """解析 `7z l -slt` 输出。

    头部结构形如：

        Path = big.7z.001
        Type = Split
        Physical Size = 102400
        Volumes = 3
        Total Physical Size = 300186
        ----
        Type = 7z                  <- 只有完整组才有第二段
        Physical Size = 300186
        ----------
        Path = big.bin             <- 文件列表，忽略
        ...

    第一段是「分卷容器」元信息。之后若出现第二段非 Split 的 Type，
    说明容器里的真实归档被成功打开了。
    """
    header = _Header()
    blocks: list[dict[str, str]] = []
    current: dict[str, str] = {}

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("---"):
            if current:
                blocks.append(current)
                current = {}
            continue
        match = _FIELD.match(stripped)
        if not match:
            continue
        current[match.group("key").strip()] = match.group("value").strip()

    if current:
        blocks.append(current)

    if blocks:
        first = blocks[0]
        header.type = first.get("Type")
        header.volumes = _to_int(first.get("Volumes"))
        header.physical_size = _to_int(first.get("Physical Size"))
        header.total_physical_size = _to_int(first.get("Total Physical Size"))

    for block in blocks[1:]:
        inner = block.get("Type")
        if inner and inner != "Split":
            header.inner_type = inner
            break

    return header


def inspect(seven_zip: Path, first_volume: Path, password: str = "") -> VolumeSet:
    """读取分卷组的元信息。"""
    first_volume = Path(first_volume)
    files = discover(first_volume)

    returncode, text = _run_listing(seven_zip, first_volume, password)
    header = _parse_header(text) if returncode == 0 else _Header()

    return VolumeSet(
        files=files,
        expected_volumes=header.volumes if header.volumes is not None else len(files),
        total_size=header.total_physical_size or 0,
        format_name=header.inner_type or (header.type or "").lower(),
        inner_opened=header.inner_type is not None,
    )


def check_complete(seven_zip: Path, path: Path, password: str = "") -> tuple[bool, str]:
    """判断分卷组是否完整。返回 (是否完整, 不完整的原因)。

    三道判据，任一不满足都判不完整：

    1. 7z 本身能否列出这个包（列不出 = 文件坏了、密码错、或不是压缩包）
    2. 磁盘上找到的文件数 与 7z 声明的 Volumes 是否一致
    3. Split 类型时，内层真实归档是否被成功打开

    `password` 是必需的：启用了加密文件名的包，不带密码连列目录都会失败。
    """
    path = Path(path)
    if not path.is_file():
        return False, f"文件不存在：{path.name}"

    files = discover(path)
    if not files:
        return False, f"找不到分卷组：{path.name}"

    returncode, text = _run_listing(seven_zip, path, password)
    if returncode != 0:
        # 加密文件名的包（-mhe=on）密码不对时 7z 报
        # "Cannot open encrypted archive. Wrong password?"
        if "Wrong password" in text or "Cannot open encrypted archive" in text:
            return False, "密码错误，无法读取压缩包（该包加密了文件名）"
        # 缺卷时 7z 会报 "Unexpected end of archive"，这属于「分卷不完整」，
        # 要给出用户能懂的提示，而不是笼统的「读不了」。
        if "Unexpected end of archive" in text:
            return (
                False,
                f"分卷不完整：磁盘上只找到 {len(files)} 个文件，"
                "压缩包的后续分卷缺失或文件名不一致。"
                "请确认同一文件夹下的分卷齐全。",
            )
        detail = " / ".join(
            line.strip()
            for line in text.splitlines()
            if line.strip() and "Copyright" not in line
        )
        return False, f"7-Zip 无法读取该压缩包：{detail[:300]}"

    # 有些情况 7z 返回 0 但输出里仍带错误（加密包头读不出来）
    if "Wrong password" in text or "Cannot open encrypted archive" in text:
        return False, "密码错误，无法读取压缩包（该包加密了文件名）"

    header = _parse_header(text)

    if header.type is None:
        return False, "无法识别压缩包结构（7-Zip 未报告 Type 字段）"

    expected = header.volumes
    if expected is not None and expected > 1 and expected != len(files):
        return (
            False,
            f"分卷不完整：磁盘上找到 {len(files)} 个文件，压缩包声明需要 {expected} 卷",
        )

    # 关键判据：分卷容器存在但内层归档打不开 —— 这正是「只改了第一卷名字」
    # 时的表现，此时 7z 解压会返回成功，却只能解出第一卷的部分数据。
    if header.type == "Split" and not header.inner_type:
        found = len(files)
        if expected is not None and expected > found:
            return (
                False,
                f"分卷不完整：磁盘上找到 {found} 个文件，压缩包声明需要 {expected} 卷",
            )
        return (
            False,
            "分卷不完整：分卷容器没有连接到后续卷（常见原因是分卷被改名，"
            "导致 7-Zip 只看到第一卷）。请确认同目录下的分卷文件名一致且齐全。",
        )

    return True, ""
