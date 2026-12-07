import random
import subprocess
import sys
from pathlib import Path

import pytest

ASSETS = Path(__file__).resolve().parent.parent / "src" / "assets"
SEVEN_ZIP = ASSETS / "7z.exe"

_SRC = Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))


@pytest.fixture(autouse=True, scope="session")
def _tcl_env():
    """整个测试会话期间保证 tcl/tk 路径就位。

    本机 venv 里的解释器找不到 tcl 数据，不设这个变量所有 UI 测试都会
    因为 TclError 而被跳过。会话级设一次，后面的用例不会互相干扰。
    """
    try:
        from core.envfix import ensure_tcl

        ensure_tcl()
    except Exception:  # noqa: BLE001
        pass
    yield


@pytest.fixture(scope="session")
def seven_zip() -> Path:
    assert SEVEN_ZIP.exists(), f"缺少内置 7z.exe: {SEVEN_ZIP}"
    return SEVEN_ZIP


@pytest.fixture
def split_archive(tmp_path, seven_zip):
    """造一个真实的 3 卷加密包（300KB 不可压缩数据 → 100KB/卷 → 3 卷）。

    返回第一卷 (.001) 的路径。
    """
    work = tmp_path / "work"
    work.mkdir()
    random.seed(42)
    (work / "big.bin").write_bytes(bytes(random.getrandbits(8) for _ in range(300_000)))
    result = subprocess.run(
        [
            str(seven_zip),
            "a",
            "-t7z",
            "-v100k",
            "-pTestPw",
            "big.7z",
            "big.bin",
            "-y",
        ],
        cwd=work,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    first = work / "big.7z.001"
    assert first.exists(), f"未生成分卷: {list(work.iterdir())}"
    return first
