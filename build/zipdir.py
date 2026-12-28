"""把构建目录压缩成可分发 zip。

PowerShell 5.1 的 Compress-Archive 写出的条目名用反斜杠
（``AutoUnzip\\AutoUnzip.exe``），不符合 ZIP 规范：7-Zip、Linux unzip、
macOS 归档实用工具会把它当作单个文件名，解压结果全部平铺。
这里用标准库 zipfile 写规范的 ``/`` 分隔符。

用法：
    python build/zipdir.py <源目录> <输出 zip>
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path


def make_zip(src_dir: Path, dest_zip: Path) -> Path:
    """把 src_dir 压缩成 dest_zip，包内顶层目录为 src_dir 的名字。

    src_dir 应为 ``.../AutoUnzip``，这样解压后得到 ``AutoUnzip/`` 一层，
    exe 与 _internal 保持同级。
    """
    src_dir = Path(src_dir).resolve()
    dest_zip = Path(dest_zip).resolve()
    if not src_dir.is_dir():
        raise FileNotFoundError(f"源目录不存在：{src_dir}")

    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    # 先写临时文件，成功后再替换：中途失败不会在 dist/ 里留下半截 zip。
    tmp_zip = dest_zip.with_name(dest_zip.name + ".tmp")
    if tmp_zip.exists():
        tmp_zip.unlink()

    try:
        with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for path in sorted(src_dir.rglob("*")):
                parts = [part.casefold() for part in path.relative_to(src_dir).parts]
                if any(part in {"logs", "config.json", ".env", ".git"}
                       or part.startswith((".autounzip_staging", "autounzip_autounzip_staging", ".env."))
                       or part.endswith(".log") for part in parts):
                    continue
                # 跳过空目录（裁剪 tzdata 后会留下 Africa/、Europe/ 这类空壳）
                if path.is_dir() and not any(path.iterdir()):
                    continue
                arcname = Path(src_dir.name) / path.relative_to(src_dir)
                # zipfile 在 Windows 上会用 os.sep 渲染，as_posix() 强制成 /
                zf.write(path, arcname.as_posix())
        tmp_zip.replace(dest_zip)
    finally:
        if tmp_zip.exists():
            tmp_zip.unlink()
    return dest_zip


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("用法：python build/zipdir.py <源目录> <输出 zip>", file=sys.stderr)
        return 2
    dest = make_zip(Path(argv[1]), Path(argv[2]))
    print(dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
