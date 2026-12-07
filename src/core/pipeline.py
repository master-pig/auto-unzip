"""两阶段解压的状态机。

这是整个工具唯一知道「先做什么、后做什么」的地方。UI 只负责调用和展示，
所有判断逻辑都在这里，便于测试。

状态流转：

    IDLE
     → VALIDATING      校验输入：文件在不在？分卷齐不齐？
     → STAGE1          第一层解压到 <源目录>/.autounzip_staging/
     → SCAN            扫暂存区，识别内层包
         ├ 0 个候选 → DONE（第一层解出就是成品，正常收尾）
         ├ 1 个候选 → STAGE2
         └ N 个候选 → AWAIT_CHOICE（等用户选）
              → STAGE2
     → STAGE2          第二层解压到最终输出目录
         └ 密码错 → 停在 STAGE2，可 retry_stage2() 原地重试，不重跑第一层
     → VERIFY
     → DONE

两条关键设计：

1. **暂存区活到 DONE 才清**。因为第二层密码错了要能在原地重试——分卷可能
   十几 GB，一次笔误重解半小时是不可接受的。

2. **第一层解出 0 个候选不是错误**。那是本来就只有一个压缩包的情况，
   应当正常结束并告诉用户。
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable

from .archiver import Extractor, make_extractor
from .magic import ARCHIVE_SUFFIX
from .scan import Candidate, ScanDecision, decide, scan_candidates
from .volumes import check_complete, discover

STAGING_NAME = ".autounzip_staging"




class Stage(Enum):
    IDLE = "idle"
    VALIDATING = "validating"
    STAGE1 = "stage1"
    SCAN = "scan"
    AWAIT_CHOICE = "await_choice"
    STAGE2 = "stage2"
    VERIFY = "verify"
    DONE = "done"
    FAILED = "failed"


@dataclass
class Pipeline:
    log: Callable[[str], None]

    stage: Stage = Stage.IDLE
    failure_reason: str = ""
    staging_dir: Path = Path()
    output_dir: Path = Path()
    source_files: list[Path] = field(default_factory=list)
    candidates: list[Candidate] = field(default_factory=list)
    outputs: list[Path] = field(default_factory=list)
    # 是否因为目标目录写不进去而换了位置（UI 据此提示用户）
    staging_fallback: bool = False
    output_fallback: bool = False
    _expected_entries: list = field(default_factory=list, repr=False)

    _extractor: Extractor | None = field(default=None, repr=False)
    _password_1: str = field(default="", repr=False)
    _password_2: str = field(default="", repr=False)
    _pending: Candidate | None = field(default=None, repr=False)
    _source_root: Path = field(default=Path(), repr=False)

    # ------------------------------------------------------------ 公开入口

    def start(self, source: Path, password_1: str, password_2: str, output_dir: Path) -> None:
        source = Path(source)
        self._password_1 = password_1
        self._password_2 = password_2 or password_1
        self.output_dir = Path(output_dir)
        self.failure_reason = ""
        self.outputs = []
        self.candidates = []
        self._pending = None
        self._last_progress = 0.0

        self.stage = Stage.VALIDATING
        if not self._validate(source):
            return

        self._source_root = source.parent
        self.staging_dir = source.parent / STAGING_NAME

        self._extractor = make_extractor(self.log)
        self.log(f"解压内核：{self._extractor.name}")

        self.exit_code = 0
        if not self._stage1():
            return
        if not self._scan():
            return
        self._run_stage2(self._pending)

    def retry_stage2(self, new_password_2: str) -> None:
        """第二层密码错了之后原地重试，不重跑第一层。"""
        if self.stage != Stage.STAGE2:
            self.log("当前状态不允许重试第二层")
            return
        if self._pending is None:
            self.log("没有待重试的内层包")
            return

        self._password_2 = new_password_2 or self._password_1
        self.failure_reason = ""
        self.log("重新尝试第二层解压……")
        self._run_stage2(self._pending)

    def choose_candidate(self, index: int) -> None:
        """用户在多个内层包中选定一个后继续。"""
        if self.stage != Stage.AWAIT_CHOICE:
            self.log("当前状态不允许选择")
            return
        if not 0 <= index < len(self.candidates):
            self.log(f"选择越界：{index}")
            return

        chosen = self.candidates[index]
        self.candidates = [chosen]
        self._pending = chosen
        self.log(f"已选择：{chosen.path.name}")
        self._run_stage2(chosen)

    def cleanup_sources(self) -> tuple[int, list[str]]:
        """删除源分片和中间产物。返回 (删除文件数, 错误列表)。"""
        if self.stage != Stage.DONE:
            return 0, ["尚未成功解压完成，不能删除源文件"]

        removed = 0
        errors: list[str] = []

        for path in self.source_files:
            try:
                resolved = path.resolve()
                if not self._inside_source_root(resolved):
                    errors.append(f"拒绝删除源目录之外的文件：{resolved}")
                    continue
                if resolved.is_file():
                    resolved.unlink()
                    removed += 1
            except OSError as exc:
                errors.append(f"删除失败 {path.name}：{exc}")

        # 暂存区整个删掉
        try:
            if self.staging_dir.is_dir():
                file_count = sum(1 for p in self.staging_dir.rglob("*") if p.is_file())
                shutil.rmtree(self.staging_dir)
                removed += file_count
        except OSError as exc:
            errors.append(f"删除暂存目录失败：{exc}")

        # 删完复核
        remaining = [p for p in self.source_files if p.exists()]
        if remaining:
            errors.append(f"仍有 {len(remaining)} 个源文件未删除")

        self.log(f"已删除 {removed} 个文件")
        return removed, errors

    # ------------------------------------------------------------ 内部步骤

    def _fail(self, reason: str) -> bool:
        self.stage = Stage.FAILED
        self.failure_reason = reason
        self.log(f"失败：{reason}")
        return False

    def _inside_source_root(self, resolved: Path) -> bool:
        try:
            resolved.relative_to(self._source_root.resolve())
            return True
        except (ValueError, OSError):
            return False

    def _validate(self, source: Path) -> bool:
        if not source.exists():
            return self._fail(f"文件不存在：{source}")

        files = discover(source)
        if not files:
            return self._fail("找不到分卷组，请确认选中的是压缩包的第一个分卷")

        self.source_files = list(files)
        self.log(f"检测到 {len(files)} 个分卷文件")

        if self._extractor is None:
            extractor = make_extractor(self.log)
            self._extractor = extractor
        exe = getattr(self._extractor, "exe", None)
        if exe is None:
            self.log("当前为降级内核，跳过 7-Zip 分卷完整性校验")
            return True

        # 必须带上第一层密码：启用了加密文件名（-mhe=on）的包，
        # 不带密码连列目录都会触发 7z 的交互式密码提示而卡死。
        ok, reason = check_complete(exe, files[0], self._password_1)
        if not ok:
            return self._fail(reason)

        if len(files) > 1:
            self.log("分卷完整性校验通过")
        return True

    def _stage1(self) -> bool:
        self.stage = Stage.STAGE1

        staging = self._pick_staging_dir()
        if staging is None:
            return self._fail(
                "找不到可写的临时目录。\n\n"
                "源文件所在的文件夹和输出目录都不允许写入。\n"
                "请把压缩包移到别的位置（例如桌面），或改用有写权限的输出目录。"
            )
        self.staging_dir = staging
        self.log(f"第一层解压 → {self.staging_dir}")

        if self.staging_dir.exists():
            try:
                shutil.rmtree(self.staging_dir)
            except OSError as exc:
                self.log(f"清理旧暂存目录失败（将复用）：{exc}")

        first = self.source_files[0]
        result = self._extractor.extract(
            first, self.staging_dir, self._password_1, on_progress=self._on_progress
        )

        if not result.ok:
            if result.error_kind == "password":
                return self._fail("第一层密码错误")
            if result.error_kind == "permission":
                return self._fail(
                    f"无法创建暂存目录：{self.staging_dir}\n\n"
                    "该位置不允许写入。可能的原因：\n"
                    "  • 安全软件（火绒 / 360 等）拦截了本程序写文件\n"
                    "  • 目标文件夹受系统保护\n\n"
                    "建议：把程序加入安全软件的信任区，"
                    "或把压缩包移动到桌面等普通文件夹后重试。"
                )
            return self._fail(f"第一层解压失败：{result.error_detail}")

        self.log("第一层解压完成")
        return True

    def _pick_staging_dir(self) -> Path | None:
        """挑一个能真正写入的暂存目录。

        优先放在源文件旁边（同盘操作最快，失败时现场好找）。

        注意：如果这里用了回退位置，`staging_fallback` 会被置位，
        UI 会据此提示用户「文件落在别处了」，不会让用户以为解到了
        自己指定的位置。
        """
        candidates: list[Path] = [self._source_root / STAGING_NAME]

        if self.output_dir != self._source_root:
            candidates.append(self.output_dir / STAGING_NAME)

        try:
            exe_dir = Path(sys.executable).resolve().parent
            candidates.append(exe_dir / STAGING_NAME)
        except (OSError, NameError):
            pass

        for env in ("TEMP", "TMP"):
            temp = os.environ.get(env)
            if temp:
                candidates.append(Path(temp) / f"AutoUnzip_{STAGING_NAME.lstrip('.')}")
                break

        home = os.environ.get("USERPROFILE") or str(Path.home())
        if home:
            candidates.append(Path(home) / f"AutoUnzip_{STAGING_NAME.lstrip('.')}")

        seen: set[str] = set()
        for index, candidate in enumerate(candidates):
            key = str(candidate).lower()
            if key in seen:
                continue
            seen.add(key)

            try:
                candidate.mkdir(parents=True, exist_ok=True)
                probe = candidate / ".write_probe"
                probe.write_text("x", encoding="utf-8")
                probe.unlink()

                if index > 0:
                    self.staging_fallback = True
                    self.log(f"源文件夹不可写，暂存区改用：{candidate}")
                return candidate
            except OSError as exc:
                self.log(f"暂存区候选不可用 {candidate}：{exc}")
                continue

        return None

    def _scan(self) -> bool:
        self.stage = Stage.SCAN
        candidates = scan_candidates(self.staging_dir)
        self.candidates = candidates
        decision = decide(candidates)

        if decision is ScanDecision.SINGLE_LAYER:
            self.log("第一层解出的就是成品，没有第二层压缩包")
            self._finish(outputs_from=self.staging_dir)
            return False

        if decision is ScanDecision.MULTIPLE:
            self.stage = Stage.AWAIT_CHOICE
            self.log(f"发现 {len(candidates)} 个内层压缩包，请选择要解压哪一个：")
            for index, cand in enumerate(candidates):
                self.log(f"  [{index + 1}] {cand.path.name}  ({cand.fmt}, {cand.size_text})")
            return False

        self._pending = candidates[0]
        self.log(f"发现内层压缩包：{candidates[0].path.name}（{candidates[0].fmt}）")
        return True

    def _run_stage2(self, candidate: Candidate | None) -> None:
        self.stage = Stage.STAGE2
        if candidate is None:
            self._fail("没有可解压的内层包")
            return

        target = self._prepare_inner(candidate)

        # 输出目录也可能写不进去（被安全软件保护 / 无权限）。
        # 逐级回退，并把最终位置明确告诉用户。
        outdir = self._pick_output_dir()
        if outdir is None:
            self._fail(
                "找不到可写的输出目录。\n\n"
                "请换一个输出目录（例如桌面或 D 盘根目录）后重试。"
            )
            return
        if outdir != self.output_dir:
            self.output_fallback = True
            self.log(f"原输出目录不可写，改用：{outdir}")
            self.output_dir = outdir

        self.log(f"第二层解压 → {self.output_dir}")

        # 记住这次解的是哪个包，并在解压**之前**读好它的条目清单。
        # 必须提前读：解完后暂存区会被清理，那时再读就晚了。
        try:
            self._expected_entries = self._extractor.list_entries(
                target, self._password_2
            )
        except Exception:  # noqa: BLE001
            self._expected_entries = []

        result = self._extractor.extract(
            target, self.output_dir, self._password_2, on_progress=self._on_progress
        )

        if not result.ok:
            if result.error_kind == "password":
                self.stage = Stage.STAGE2
                self.failure_reason = "第二层密码错误"
                self.log("第二层密码错误。可以修改密码后重试，无需重跑第一层。")
                return
            if result.error_kind == "permission":
                self._fail(
                    f"无法写入输出目录：{self.output_dir}\n\n"
                    "该位置不允许写入。请换一个输出目录后重试。"
                )
                return
            self._fail(f"第二层解压失败：{result.error_detail}")
            return

        self._verify()

    def _pick_output_dir(self) -> Path | None:
        """挑一个能真正写入的输出目录。"""
        candidates = [self.output_dir, self.output_dir / "AutoUnzip_输出"]

        try:
            exe_dir = Path(sys.executable).resolve().parent
            candidates.append(exe_dir / "解压完成")
        except (OSError, NameError):
            pass

        home = os.environ.get("USERPROFILE") or str(Path.home())
        if home:
            candidates.append(Path(home) / "Desktop" / "解压完成")
            candidates.append(Path(home) / "解压完成")

        seen: set[str] = set()
        for candidate in candidates:
            key = str(candidate).lower()
            if key in seen:
                continue
            seen.add(key)
            try:
                candidate.mkdir(parents=True, exist_ok=True)
                probe = candidate / ".write_probe"
                probe.write_text("x", encoding="utf-8")
                probe.unlink()
                return candidate
            except OSError as exc:
                self.log(f"输出目录候选不可用 {candidate}：{exc}")
                continue

        return None

    def _prepare_inner(self, candidate: Candidate) -> Path:
        """确保内层包有正确的后缀。

        实测过 7-Zip 靠内容嗅探、不看扩展名，所以多数情况直接就能解。
        但内层若是**分卷**，卷组命名必须一致，否则 7-Zip 只会认定第一卷，
        解出截断文件却返回成功。这里统一补齐命名。
        """
        path = candidate.path
        expected_suffix = ARCHIVE_SUFFIX.get(candidate.fmt, "")

        # 已经是分卷组的第一卷，先校验完整性
        volumes = discover(path)
        if len(volumes) > 1:
            exe = getattr(self._extractor, "exe", None)
            if exe is not None:
                ok, reason = check_complete(exe, path, self._password_2)
                if not ok:
                    self.log(f"警告：内层分卷可能不完整 —— {reason}")
            return path

        if expected_suffix and not path.name.lower().endswith(expected_suffix):
            new_path = path.with_suffix(expected_suffix)
            try:
                if new_path.exists():
                    new_path.unlink()
                path.rename(new_path)
                self.log(f"改名：{path.name} → {new_path.name}")
                # 候选对象指向新路径，否则重试时会拿着旧名字找不到文件
                candidate.path = new_path
                return new_path
            except OSError as exc:
                self.log(f"改名失败（将直接尝试解压）：{exc}")

        return path

    def _verify(self) -> None:
        self.stage = Stage.VERIFY

        # 解压前读好的条目清单：这是「本次应该解出什么」的权威依据。
        expected: list[tuple[str, int]] = list(getattr(self, "_expected_entries", []) or [])

        try:
            after = {p for p in self.output_dir.rglob("*") if p.is_file()}
        except OSError as exc:
            self._fail(f"无法检查输出目录：{exc}")
            return

        if not after and not expected:
            self._fail("解压完成但输出目录是空的，可能是密码错误或文件损坏")
            return

        # 以归档清单为准，逐个确认文件是否真的落地了。
        # 不能靠对比解压前后的文件系统：同名文件被覆盖时，内容、大小、
        # 修改时间都可能完全一样，从外部看不出任何变化。
        produced: list[Path] = []
        missing: list[str] = []
        for name, _size in expected:
            candidate = self.output_dir / Path(name.replace("\\", "/"))
            if candidate.is_file():
                produced.append(candidate)
            else:
                missing.append(name)

        if missing:
            preview = "、".join(missing[:3])
            more = f" 等 {len(missing)} 个" if len(missing) > 3 else ""
            self._fail(
                f"解压后缺少 {len(missing)} 个文件：{preview}{more}\n\n"
                "可能是磁盘空间不足、写入被拦截，或压缩包损坏。"
            )
            return

        if produced:
            self.outputs = sorted(produced)
            if expected:
                self.log(
                    f"第二层解压完成，共 {len(produced)} 个文件"
                    "（按压缩包内容清单核对）"
                )
            else:
                # 拿不到清单时退回文件系统统计，只作参考
                self.outputs = sorted(after)
                self.log(f"第二层解压完成，输出目录共 {len(after)} 个文件")
            self._finish(outputs_from=None)
            return

        # 清单为空且目录非空：无法核对，按成功处理
        self.outputs = sorted(after)
        self.log(f"第二层解压完成，输出目录共 {len(after)} 个文件")
        self._finish(outputs_from=None)

    def _finish(self, outputs_from: Path | None) -> None:
        if outputs_from is not None:
            # 单层包：把暂存区的内容搬到输出目录
            self.output_dir.mkdir(parents=True, exist_ok=True)
            self._move_tree(outputs_from, self.output_dir)
            try:
                self.outputs = [p for p in self.output_dir.rglob("*") if p.is_file()]
            except OSError:
                self.outputs = []

        self.stage = Stage.DONE
        self.log(f"解压成功，输出目录：{self.output_dir}")

        if self.staging_dir.is_dir():
            try:
                shutil.rmtree(self.staging_dir)
                self.log("已清理中间产物")
            except OSError as exc:
                self.log(f"清理中间产物失败（不影响成品）：{exc}")

        # 全部完成，进度走满
        if self.progress_callback is not None:
            self._last_progress = 100.0
            self.progress_callback(100)

    def _move_tree(self, src: Path, dst: Path) -> None:
        for item in src.iterdir():
            target = dst / item.name
            try:
                if item.is_dir():
                    shutil.copytree(item, target, dirs_exist_ok=True)
                else:
                    if target.exists():
                        target.unlink()
                    shutil.copy2(item, target)
            except OSError as exc:
                self.log(f"复制失败 {item.name}：{exc}")

    def _on_progress(self, percent: int) -> None:
        """把单个阶段的 0-100% 映射到整体进度上。

        两个阶段不能各自把 0-100% 直接丢给同一个进度条：第一层解完就到
        100%，第二层开始又回落到 0%，看起来像「已经完成又在重来」，而且
        中间包通常很小，第二层几乎瞬间完成，进度条基本不动。

        这里按阶段分配区间，让进度条单调上升：
            第一层 0% - 30%
            第二层 30% - 95%
            收尾   95% - 100%
        """
        if self.progress_callback is None:
            return

        percent = max(0, min(100, int(percent)))

        if self.stage is Stage.STAGE1:
            start, span = 0.0, 30.0
        elif self.stage is Stage.STAGE2:
            start, span = 30.0, 65.0
        else:
            start, span = 95.0, 5.0

        overall = start + span * percent / 100.0

        # 进度条只允许向前，不回退
        if overall < self._last_progress:
            overall = self._last_progress
        self._last_progress = overall

        self.progress_callback(int(round(overall)))

    progress_callback: Callable[[int], None] | None = field(default=None, repr=False)
    _last_progress: float = field(default=0.0, repr=False)
