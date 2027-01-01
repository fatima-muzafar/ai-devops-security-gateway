"""Phase 16 Stage 4: the freeze list (decisions.md #161, #173)."""
import json

import pytest

from ml.evaluation import phase16_freeze as fz


@pytest.fixture
def tree(tmp_path):
    for names in fz.GROUPS.values():
        for name in names:
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_bytes(b"a = 1\nb = 2\n")
    return tmp_path


def test_a_fresh_freeze_has_no_differences(tree):
    out = tree / "freeze.json"
    fz.write(tree, out)
    assert fz.differences(json.loads(out.read_text(encoding="utf-8")), fz.compute(tree)) == []
    with pytest.raises(FileExistsError):
        fz.write(tree, out)


def test_a_changed_file_is_named(tree):
    frozen = fz.compute(tree)
    (tree / fz.MODEL[0]).write_bytes(b"other model")
    assert fz.differences(frozen, fz.compute(tree)) == [fz.MODEL[0]]


def test_windows_line_ends_do_not_change_a_source_hash(tree):
    frozen = fz.compute(tree)
    (tree / fz.SOURCES[0]).write_bytes(b"a = 1\r\nb = 2\r\n")
    assert fz.differences(frozen, fz.compute(tree)) == []


def test_a_missing_file_stops_the_freeze(tree):
    (tree / fz.MODEL[1]).unlink()
    with pytest.raises(FileNotFoundError):
        fz.compute(tree)


def test_frozen_sources_have_not_changed():
    """Sources only: the model and the sets are local, git-ignored files."""
    if not fz.FREEZE_FILE.exists():
        pytest.skip("freeze.json is not written yet")
    frozen = json.loads(fz.FREEZE_FILE.read_text(encoding="utf-8"))
    current = {name: fz.file_hash(fz.BACKEND_DIR / name, text=True) for name in fz.SOURCES}
    assert fz.differences(frozen, {"sources": current}) == []
