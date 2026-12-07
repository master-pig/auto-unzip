from src.core.magic import ARCHIVE_SUFFIX, detect_format


def _write(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data)
    return p


def test_detect_7z(tmp_path):
    p = _write(tmp_path, "a.bin", bytes.fromhex("377abcaf271c") + b"\x00" * 10)
    assert detect_format(p) == "7z"


def test_detect_rar4(tmp_path):
    p = _write(tmp_path, "a.bin", bytes.fromhex("526172211a0700") + b"\x00" * 10)
    assert detect_format(p) == "rar"


def test_detect_rar5(tmp_path):
    p = _write(tmp_path, "a.bin", bytes.fromhex("526172211a070100") + b"\x00" * 10)
    assert detect_format(p) == "rar"


def test_detect_zip(tmp_path):
    p = _write(tmp_path, "a.bin", bytes.fromhex("504b0304") + b"\x00" * 10)
    assert detect_format(p) == "zip"


def test_detect_empty_zip(tmp_path):
    p = _write(tmp_path, "a.bin", bytes.fromhex("504b0506") + b"\x00" * 10)
    assert detect_format(p) == "zip"


def test_detect_gzip(tmp_path):
    p = _write(tmp_path, "a.bin", bytes.fromhex("1f8b") + b"\x00" * 10)
    assert detect_format(p) == "gzip"


def test_detect_xz(tmp_path):
    p = _write(tmp_path, "a.bin", bytes.fromhex("fd377a585a00") + b"\x00" * 10)
    assert detect_format(p) == "xz"


def test_detect_bzip2(tmp_path):
    p = _write(tmp_path, "a.bin", b"BZh9" + b"\x00" * 10)
    assert detect_format(p) == "bzip2"


def test_detect_tar(tmp_path):
    # tar 魔数在偏移 257
    data = b"\x00" * 257 + b"ustar" + b"\x00" * 100
    p = _write(tmp_path, "a.bin", data)
    assert detect_format(p) == "tar"


def test_detect_unknown_returns_none(tmp_path):
    p = _write(tmp_path, "a.txt", b"hello world, this is plain text")
    assert detect_format(p) is None


def test_detect_empty_file_returns_none(tmp_path):
    p = _write(tmp_path, "empty.bin", b"")
    assert detect_format(p) is None


def test_detect_missing_file_returns_none(tmp_path):
    assert detect_format(tmp_path / "nope.bin") is None


def test_detect_short_file_does_not_raise(tmp_path):
    """只有 2 字节的文件不能被误判，也不能抛异常。"""
    p = _write(tmp_path, "tiny.bin", b"\x37\x7a")
    assert detect_format(p) is None


def test_suffix_map():
    assert ARCHIVE_SUFFIX["7z"] == ".7z"
    assert ARCHIVE_SUFFIX["rar"] == ".rar"
    assert ARCHIVE_SUFFIX["zip"] == ".zip"
    assert ARCHIVE_SUFFIX["tar"] == ".tar"
