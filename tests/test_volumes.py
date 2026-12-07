from src.core.volumes import discover


def _touch(d, *names):
    for n in names:
        (d / n).write_bytes(b"x")


def test_single_archive_without_volume_number(tmp_path):
    _touch(tmp_path, "movie.7z")
    assert discover(tmp_path / "movie.7z") == [tmp_path / "movie.7z"]


def test_standard_7z_volumes(tmp_path):
    _touch(tmp_path, "a.7z.001", "a.7z.002", "a.7z.003")
    assert discover(tmp_path / "a.7z.001") == [
        tmp_path / "a.7z.001",
        tmp_path / "a.7z.002",
        tmp_path / "a.7z.003",
    ]


def test_volumes_without_format_prefix(tmp_path):
    _touch(tmp_path, "b.001", "b.002")
    assert discover(tmp_path / "b.001") == [tmp_path / "b.001", tmp_path / "b.002"]


def test_gap_stops_at_first_missing(tmp_path):
    _touch(tmp_path, "c.7z.001", "c.7z.002", "c.7z.004")
    assert discover(tmp_path / "c.7z.001") == [
        tmp_path / "c.7z.001",
        tmp_path / "c.7z.002",
    ]


def test_part1_rar(tmp_path):
    _touch(tmp_path, "d.part1.rar", "d.part2.rar")
    assert discover(tmp_path / "d.part1.rar") == [
        tmp_path / "d.part1.rar",
        tmp_path / "d.part2.rar",
    ]


def test_starting_from_middle_volume_still_finds_full_set(tmp_path):
    """用户可能随手选了 .002，应该回溯到 .001 给出整组。"""
    _touch(tmp_path, "e.7z.001", "e.7z.002")
    assert discover(tmp_path / "e.7z.002") == [
        tmp_path / "e.7z.001",
        tmp_path / "e.7z.002",
    ]


def test_chinese_filename(tmp_path):
    _touch(tmp_path, "中文名字.7z.001", "中文名字.7z.002")
    assert len(discover(tmp_path / "中文名字.7z.001")) == 2


def test_double_digit_volume_numbers(tmp_path):
    """7z 默认卷号是三位数，但别的工具可能不加前导零。"""
    _touch(tmp_path, "f.7z.1", "f.7z.2", "f.7z.3")
    assert discover(tmp_path / "f.7z.1") == [
        tmp_path / "f.7z.1",
        tmp_path / "f.7z.2",
        tmp_path / "f.7z.3",
    ]


def test_nonexistent_path_returns_empty(tmp_path):
    assert discover(tmp_path / "ghost.7z.001") == []
