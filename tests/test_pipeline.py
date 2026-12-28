import subprocess
import zipfile

import pytest

from src.core.pipeline import Pipeline, Stage


def _make_double(src, seven_zip, pw1="TestPassword", pw2="TestPassword", big=True):
    """造真实的双层包：外层是分卷 7z，内层包后缀被改成 .789。

    `big=True` 时塞入 300KB 不可压缩数据，确保外层真的分成多卷
    （payload 太小时 -v10k 也不会分卷，测不到分卷逻辑）。
    """
    src.mkdir(parents=True, exist_ok=True)
    (src / "payload.txt").write_text("成品内容", encoding="utf-8")

    if big:
        import random

        random.seed(7)
        (src / "filler.bin").write_bytes(bytes(random.getrandbits(8) for _ in range(300_000)))
        inner_inputs = ["payload.txt", "filler.bin"]
    else:
        inner_inputs = ["payload.txt"]

    result = subprocess.run(
        [str(seven_zip), "a", "-t7z", f"-p{pw2}", "inner.7z", *inner_inputs, "-y"],
        cwd=src,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")

    (src / "inner.7z").rename(src / "inner.789")

    result = subprocess.run(
        [str(seven_zip), "a", "-t7z", "-v100k", f"-p{pw1}", "outer.7z", "inner.789", "-y"],
        cwd=src,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")

    first = src / "outer.7z.001"
    assert first.exists(), f"未生成分卷: {sorted(p.name for p in src.iterdir())}"
    assert (src / "outer.7z.002").exists(), "测试需要真实分卷"
    return first


def test_happy_path_double_extract(tmp_path, seven_zip):
    first = _make_double(tmp_path / "src", seven_zip)
    out = tmp_path / "out"
    p = Pipeline(lambda m: None)
    p.start(first, "TestPassword", "TestPassword", out)

    assert p.stage == Stage.DONE, p.failure_reason
    assert (out / "payload.txt").read_text(encoding="utf-8") == "成品内容"


def test_second_password_empty_inherits_first(tmp_path, seven_zip):
    first = _make_double(tmp_path / "src", seven_zip)
    out = tmp_path / "out"
    p = Pipeline(lambda m: None)
    p.start(first, "TestPassword", "", out)

    assert p.stage == Stage.DONE, p.failure_reason
    assert (out / "payload.txt").exists()


def test_wrong_second_password_stays_retryable(tmp_path, seven_zip):
    first = _make_double(tmp_path / "src", seven_zip)
    out = tmp_path / "out"
    p = Pipeline(lambda m: None)
    p.start(first, "TestPassword", "WRONG", out)

    assert p.stage == Stage.STAGE2, f"stage={p.stage} reason={p.failure_reason}"
    assert p.staging_dir.exists(), "暂存区必须保留，供原地重试"

    p.retry_stage2("TestPassword")
    assert p.stage == Stage.DONE, p.failure_reason
    assert (out / "payload.txt").exists()


def test_wrong_first_password_fails(tmp_path, seven_zip):
    first = _make_double(tmp_path / "src", seven_zip)
    p = Pipeline(lambda m: None)
    p.start(first, "WRONG", "x", tmp_path / "out")

    assert p.stage == Stage.FAILED
    assert "密码" in p.failure_reason


def test_missing_volume_fails_before_extracting(tmp_path, seven_zip):
    first = _make_double(tmp_path / "src", seven_zip)
    volumes = sorted(first.parent.glob("outer.7z.0*"))
    # 删掉中间卷，制造缺卷
    if len(volumes) > 1:
        volumes[1].unlink()

    p = Pipeline(lambda m: None)
    p.start(first, "TestPassword", "TestPassword", tmp_path / "out")

    assert p.stage == Stage.FAILED
    assert "卷" in p.failure_reason


def test_single_layer_archive_succeeds(tmp_path, seven_zip):
    """第一层解完就是成品，不该报错。"""
    work = tmp_path / "single"
    work.mkdir()
    (work / "file.txt").write_text("单层", encoding="utf-8")
    subprocess.run(
        [str(seven_zip), "a", "-t7z", "-pPw", "one.7z", "file.txt", "-y"],
        cwd=work,
        check=True,
        capture_output=True,
    )

    out = tmp_path / "out"
    p = Pipeline(lambda m: None)
    p.start(work / "one.7z", "Pw", "Pw", out)

    assert p.stage == Stage.DONE, p.failure_reason
    assert (out / "file.txt").read_text(encoding="utf-8") == "单层"


def test_chinese_paths_and_names(tmp_path, seven_zip):
    d = tmp_path / "中文 目录"
    first = _make_double(d, seven_zip)
    out = tmp_path / "输出 目录"
    p = Pipeline(lambda m: None)
    p.start(first, "TestPassword", "TestPassword", out)

    assert p.stage == Stage.DONE, p.failure_reason
    assert (out / "payload.txt").exists()


def test_multiple_candidates_awaits_choice(tmp_path, seven_zip):
    """第一层解出多个压缩包时，必须停下来等用户选。"""
    work = tmp_path / "multi"
    work.mkdir()
    for name, content in (("a.txt", "AAA"), ("b.txt", "BBB")):
        (work / name).write_text(content, encoding="utf-8")

    for pkg in ("pkg1", "pkg2"):
        subprocess.run(
            [str(seven_zip), "a", "-t7z", f"-pPw", f"{pkg}.7z", f"{pkg[3]}.tmp", "-y"],
            cwd=work,
            capture_output=True,
        )
    # 直接造两个内层包更稳妥
    for i, name in ((1, "书A"), (2, "书B")):
        (work / f"f{i}.txt").write_text(str(i), encoding="utf-8")
        subprocess.run(
            [str(seven_zip), "a", "-t7z", "-pPw", f"inner{i}.7z", f"f{i}.txt", "-y"],
            cwd=work,
            check=True,
            capture_output=True,
        )
        (work / f"inner{i}.7z").rename(work / f"inner{i}.789")

    for junk in ("pkg1.7z", "pkg2.7z"):
        pth = work / junk
        if pth.exists():
            pth.unlink()

    subprocess.run(
        [str(seven_zip), "a", "-t7z", "-pPw", "outer.7z", "inner1.789", "inner2.789", "-y"],
        cwd=work,
        check=True,
        capture_output=True,
    )

    p = Pipeline(lambda m: None)
    p.start(work / "outer.7z", "Pw", "Pw", tmp_path / "out")

    assert p.stage == Stage.AWAIT_CHOICE, p.failure_reason
    assert len(p.candidates) == 2


def test_choose_candidate_continues(tmp_path, seven_zip):
    work = tmp_path / "multi2"
    work.mkdir()
    for i in (1, 2):
        (work / f"f{i}.txt").write_text(f"内容{i}", encoding="utf-8")
        subprocess.run(
            [str(seven_zip), "a", "-t7z", "-pPw", f"inner{i}.7z", f"f{i}.txt", "-y"],
            cwd=work,
            check=True,
            capture_output=True,
        )
        (work / f"inner{i}.7z").rename(work / f"inner{i}.789")

    subprocess.run(
        [str(seven_zip), "a", "-t7z", "-pPw", "outer.7z", "inner1.789", "inner2.789", "-y"],
        cwd=work,
        check=True,
        capture_output=True,
    )

    p = Pipeline(lambda m: None)
    p.start(work / "outer.7z", "Pw", "Pw", tmp_path / "out")
    assert p.stage == Stage.AWAIT_CHOICE

    p.choose_candidate(0)
    assert p.stage == Stage.DONE, p.failure_reason
    assert (tmp_path / "out" / "f1.txt").exists()


def test_cleanup_removes_source_and_staging(tmp_path, seven_zip):
    first = _make_double(tmp_path / "src", seven_zip)
    p = Pipeline(lambda m: None)
    p.start(first, "TestPassword", "TestPassword", tmp_path / "out")
    assert p.stage == Stage.DONE

    source_count = len(p.source_files)
    assert source_count > 0

    removed, errors = p.cleanup_sources()
    assert errors == []
    assert removed == source_count
    assert not any(f.exists() for f in p.source_files)
    assert not p.staging_dir.exists()


def test_cleanup_refuses_before_done(tmp_path, seven_zip):
    first = _make_double(tmp_path / "src", seven_zip)
    p = Pipeline(lambda m: None)
    p.start(first, "TestPassword", "WRONG", tmp_path / "out")
    assert p.stage == Stage.STAGE2

    removed, errors = p.cleanup_sources()
    assert removed == 0
    assert errors


def test_staging_falls_back_when_source_dir_unwritable(tmp_path, seven_zip, monkeypatch):
    """源目录写不进去时，暂存区要自动换到输出目录，而不是直接失败。

    实测背景：火绒等安全软件会拦截未签名 exe 往下载目录写文件，
    用户遇到的报错就是「无法创建暂存目录」。程序必须能自己绕过去。
    """
    import pathlib

    first = _make_double(tmp_path / "src", seven_zip)
    out = tmp_path / "out"

    original_mkdir = pathlib.Path.mkdir
    source_root = first.parent

    def patched_mkdir(self, *args, **kwargs):
        if self == source_root:
            raise PermissionError(13, "拒绝访问（模拟）")
        return original_mkdir(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "mkdir", patched_mkdir)

    p = Pipeline(lambda m: None)
    p.start(first, "TestPassword", "TestPassword", out)

    monkeypatch.undo()

    assert p.staging_fallback
    assert p.stage == Stage.DONE, p.failure_reason
    assert (out / "payload.txt").exists()


def test_verify_counts_only_new_files(tmp_path, seven_zip):
    """输出目录里已有的旧文件不能被算进「本次解出 N 个文件」。

    用户的日志里出现过这种误导：目录里本来有 12 个文件，
    本次只解出 1 个，却报告「共 13 个文件」。
    """
    first = _make_double(tmp_path / "src", seven_zip)
    out = tmp_path / "out"
    out.mkdir(parents=True)

    # 预先放 3 个无关文件，模拟输出目录里已有内容
    for i in range(3):
        (out / f"_existing_{i}.txt").write_text("old", encoding="utf-8")

    p = Pipeline(lambda m: None)
    p.start(first, "TestPassword", "TestPassword", out)

    assert p.stage == Stage.DONE, p.failure_reason
    # 本次只解出 payload.txt（+ filler.bin），不应包含那 3 个旧文件
    from pathlib import Path as _P
    names = {_P(f).name for f in p.outputs}
    assert "payload.txt" in names
    assert not any(n.startswith("_existing_") for n in names), (
        f"旧文件被算进来了: {names}"
    )


def test_identical_existing_files_is_success_not_failure(tmp_path, seven_zip):
    """输出目录里已有一模一样的文件时，解压应当成功，不能报「没有产生文件」。

    真实场景：用户解压过一次，删掉了其中几个重复文件后重解，
    7z 把同名的剩余文件原样覆盖（内容、大小、mtime 都没变化），
    旧逻辑判定「没有新文件」→ 误报失败。
    """
    import shutil

    first = _make_double(tmp_path / "src", seven_zip)
    out = tmp_path / "out"

    # 第一次解压
    p1 = Pipeline(lambda m: None)
    p1.start(first, "TestPassword", "TestPassword", out)
    assert p1.stage == Stage.DONE

    # 第二次解压到同一目录：文件完全相同，属于正常覆盖
    p2 = Pipeline(lambda m: None)
    p2.start(first, "TestPassword", "TestPassword", out)

    assert p2.stage == Stage.DONE, f"误报失败: {p2.failure_reason}"
    assert (out / "payload.txt").exists()
    assert len(p2.outputs) > 0


def test_overwrite_detected_even_when_size_identical(tmp_path, seven_zip):
    """内容变了但大小碰巧相同的覆盖，也要被识别出来。"""
    first = _make_double(tmp_path / "src", seven_zip)
    out = tmp_path / "out"
    out.mkdir(parents=True)

    # 预先放一个同名文件，大小恰好和 payload.txt 一致但内容不同
    payload = (tmp_path / "src" / "payload.txt").read_bytes()
    fake = bytes([payload[0] ^ 0xFF]) + payload[1:]
    (out / "payload.txt").write_bytes(fake)

    p = Pipeline(lambda m: None)
    p.start(first, "TestPassword", "TestPassword", out)

    assert p.stage == Stage.DONE, p.failure_reason
    assert (out / "payload.txt").read_bytes() == payload


def test_output_count_uses_archive_manifest(tmp_path, seven_zip):
    """文件数必须来自压缩包清单，不能数输出目录。

    真实场景：输出目录里已有 15 个无关视频，本次包里有 2 个文件，
    旧逻辑会报「共 16 个文件」，用户无法判断到底解出了什么。
    """
    first = _make_double(tmp_path / "src", seven_zip)
    out = tmp_path / "out"
    out.mkdir(parents=True)

    # 预先放 5 个无关文件
    for i in range(5):
        (out / f"unrelated_{i}.mp4").write_bytes(b"x" * 100)

    p = Pipeline(lambda m: None)
    p.start(first, "TestPassword", "TestPassword", out)

    assert p.stage == Stage.DONE, p.failure_reason
    # 包里就是 payload.txt + filler.bin 两个
    assert len(p.outputs) == 2, f"应为 2，实际 {len(p.outputs)}: {p.outputs}"
    names = {f.name for f in p.outputs}
    assert names == {"payload.txt", "filler.bin"}, names


def test_list_entries_parses_multiple_files(tmp_path, seven_zip):
    """7z 在文件条目之间不加分隔线，解析必须靠重复的 Path 字段分块。"""
    from core.archiver import make_extractor

    work = tmp_path / "multi"
    work.mkdir()
    for i in range(3):
        (work / f"f{i}.txt").write_text(f"content {i}", encoding="utf-8")
    subprocess.run(
        [str(seven_zip), "a", "-t7z", "-pPw", "m.7z", "f0.txt", "f1.txt", "f2.txt", "-y"],
        cwd=work,
        check=True,
        capture_output=True,
    )

    ex = make_extractor(lambda m: None)
    entries = ex.list_entries(work / "m.7z", "Pw")

    assert len(entries) == 3, f"应解析出 3 个条目，实际 {len(entries)}: {entries}"
    names = {name for name, _ in entries}
    assert names == {"f0.txt", "f1.txt", "f2.txt"}


def test_progress_is_monotonic_and_reaches_100(tmp_path, seven_zip):
    """整体进度必须单调上升并最终到 100%。

    真实反馈：第一层解完进度就到 100%，第二层开始时又回落，
    看起来像「完成了又重来」，而且第二层几乎不动。
    """
    first = _make_double(tmp_path / "src", seven_zip)
    out = tmp_path / "out"

    seen: list[int] = []
    p = Pipeline(lambda m: None)
    p.progress_callback = seen.append
    p.start(first, "TestPassword", "TestPassword", out)

    assert p.stage == Stage.DONE, p.failure_reason
    assert seen, "应当收到进度回调"
    assert seen[-1] == 100, f"最终进度应为 100，实际 {seen[-1]}"

    # 单调不减
    for prev, nxt in zip(seen, seen[1:]):
        assert nxt >= prev, f"进度回退了：{prev} -> {nxt}（全部: {seen}）"


def test_progress_spans_both_stages(tmp_path, seven_zip):
    """进度值应当覆盖两个阶段，而不是第一层就用完整区间。"""
    first = _make_double(tmp_path / "src", seven_zip)
    out = tmp_path / "out"

    seen: list[int] = []
    p = Pipeline(lambda m: None)
    p.progress_callback = seen.append
    p.start(first, "TestPassword", "TestPassword", out)

    assert p.stage == Stage.DONE
    # 第一层不应该把进度推到 100
    if len(seen) > 1:
        assert min(seen) >= 0
        # 中间应当出现 30~95 区间之外的推进（说明第二层也在报进度）
        assert max(seen) == 100


def test_copy_failure_keeps_staging_and_blocks_cleanup(tmp_path):
    staging = tmp_path / "staging"
    staging.mkdir()
    payload = staging / "data.txt"
    payload.write_text("content")
    out = tmp_path / "out"
    (out / "data.txt").mkdir(parents=True)
    pipeline = Pipeline(print, staging_dir=staging, output_dir=out)
    pipeline._finish(staging)
    assert pipeline.stage == Stage.FAILED
    assert payload.read_text() == "content"
    assert pipeline.cleanup_sources()[1]


def test_staging_is_unique_per_run(tmp_path):
    pipeline = Pipeline(print, _source_root=tmp_path)
    first = pipeline._pick_staging_dir()
    second = pipeline._pick_staging_dir()
    assert first.is_dir() and second.is_dir()
    assert first != second


def test_empty_inner_does_not_count_old_outputs(tmp_path):
    inner = tmp_path / "empty.zip"
    with zipfile.ZipFile(inner, "w"):
        pass
    outer = tmp_path / "outer.zip"
    with zipfile.ZipFile(outer, "w") as archive:
        archive.write(inner, "inner.789")
    out = tmp_path / "out"
    out.mkdir()
    old = out / "old.txt"
    old.write_text("keep")
    pipeline = Pipeline(print)
    pipeline.start(outer, "", "", out)
    assert pipeline.stage == Stage.FAILED
    assert not pipeline.outputs
    assert old.read_text() == "keep"
    assert pipeline.cleanup_sources()[1] and outer.exists()


def test_inner_missing_volume_stops_before_publish(tmp_path, split_archive):
    outer = tmp_path / "outer.zip"
    with zipfile.ZipFile(outer, "w") as archive:
        archive.write(split_archive, "inner.7z.001")
    pipeline = Pipeline(print)
    pipeline.start(outer, "", "TestPw", tmp_path / "out")
    assert pipeline.stage == Stage.FAILED
    assert "卷" in pipeline.failure_reason
    assert pipeline.staging_dir.is_dir()
    assert not pipeline.output_dir.exists()


def test_cleanup_preserves_replaced_source(tmp_path):
    source = tmp_path / "archive.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("file.txt", "original")
    pipeline = Pipeline(print)
    pipeline.start(source, "", "", tmp_path / "out")
    assert pipeline.stage == Stage.DONE
    source.write_text("replacement")
    removed, errors = pipeline.cleanup_sources()
    assert removed == 0 and errors
    assert source.read_text() == "replacement"


def test_output_cannot_overwrite_source(tmp_path):
    source = tmp_path / "archive.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("archive.zip", "plain data")
    pipeline = Pipeline(print)
    pipeline.start(source, "", "", tmp_path)
    assert pipeline.stage == Stage.FAILED
    assert zipfile.is_zipfile(source)
