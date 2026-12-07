from src.core.scan import Candidate, ScanDecision, decide, scan_candidates

MAGIC_7Z = bytes.fromhex("377abcaf271c") + b"\x00" * 20
MAGIC_ZIP = bytes.fromhex("504b0304") + b"\x00" * 20
PLAIN = b"just some text\n"


def test_zero_candidates_is_single_layer(tmp_path):
    (tmp_path / "movie.mkv").write_bytes(PLAIN)
    (tmp_path / "readme.txt").write_bytes(PLAIN)
    assert decide(scan_candidates(tmp_path)) == ScanDecision.SINGLE_LAYER


def test_one_candidate(tmp_path):
    (tmp_path / "inner.789").write_bytes(MAGIC_7Z)
    (tmp_path / "readme.txt").write_bytes(PLAIN)
    cands = scan_candidates(tmp_path)
    assert len(cands) == 1
    assert cands[0].fmt == "7z"
    assert decide(cands) == ScanDecision.ONE_CANDIDATE


def test_multiple_candidates(tmp_path):
    (tmp_path / "a.7z").write_bytes(MAGIC_7Z)
    (tmp_path / "b.zip").write_bytes(MAGIC_ZIP)
    assert decide(scan_candidates(tmp_path)) == ScanDecision.MULTIPLE


def test_does_not_recurse_into_subdirs_when_top_level_has_files(tmp_path):
    """内层包自带的 sample.zip 之类不能被误判成候选。"""
    (tmp_path / "a.7z").write_bytes(MAGIC_7Z)
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "b.7z").write_bytes(MAGIC_7Z)
    assert len(scan_candidates(tmp_path)) == 1


def test_descends_when_top_empty_and_single_subdir(tmp_path):
    sub = tmp_path / "唯一目录"
    sub.mkdir()
    (sub / "inner.7z").write_bytes(MAGIC_7Z)
    cands = scan_candidates(tmp_path)
    assert len(cands) == 1
    assert cands[0].path.parent == sub


def test_top_level_files_present_but_none_are_archives(tmp_path):
    """顶层有文件但都不是压缩包，且只有一个子目录 —— 仍然算单层。"""
    (tmp_path / "readme.txt").write_bytes(PLAIN)
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "inner.7z").write_bytes(MAGIC_7Z)
    cands = scan_candidates(tmp_path)
    assert len(cands) == 1


def test_nonexistent_staging_returns_empty(tmp_path):
    assert scan_candidates(tmp_path / "ghost") == []


def test_candidate_reports_size(tmp_path):
    data = MAGIC_7Z + b"x" * 100
    (tmp_path / "inner.7z").write_bytes(data)
    cands = scan_candidates(tmp_path)
    assert cands[0].size == len(data)


def test_candidate_is_dataclass(tmp_path):
    (tmp_path / "inner.7z").write_bytes(MAGIC_7Z)
    cands = scan_candidates(tmp_path)
    assert isinstance(cands[0], Candidate)
