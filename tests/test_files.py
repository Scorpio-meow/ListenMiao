import os

import pytest

from app import files
from app.files import remove_partials, write_atomic


def test_a_save_that_fails_leaves_the_old_file_and_no_copy(tmp_path, monkeypatch):
    target = tmp_path / "result.json"
    write_atomic(target, "舊")

    def refuse(source, destination):
        raise PermissionError("使用中")

    monkeypatch.setattr(files.os, "replace", refuse)
    with pytest.raises(PermissionError):
        write_atomic(target, "新")
    assert target.read_text(encoding="utf-8") == "舊"
    assert list(tmp_path.iterdir()) == [target]


def test_a_planted_link_is_replaced_instead_of_followed(tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("別人的檔案", encoding="utf-8")
    target = tmp_path / "result.json"
    try:
        os.symlink(outside, tmp_path / "result.json.partial")
    except OSError:
        pytest.skip("這個帳號不能建立符號連結")
    write_atomic(target, b"new")
    assert outside.read_text(encoding="utf-8") == "別人的檔案"
    assert target.read_bytes() == b"new"


def test_copies_left_by_an_interrupted_save_are_removed(tmp_path):
    results = tmp_path / "results"
    results.mkdir()
    (results / "abc.json.partial").write_text("逐字稿", encoding="utf-8")
    (tmp_path / "models.partial").mkdir()
    (tmp_path / "glossary.json").write_text("{}", encoding="utf-8")
    remove_partials(tmp_path, results, tmp_path / "missing")
    assert list(results.iterdir()) == []
    assert (tmp_path / "models.partial").is_dir()
    assert (tmp_path / "glossary.json").exists()
