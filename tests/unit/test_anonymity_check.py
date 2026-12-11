import zipfile

import pytest

from tools import anonymity_check as anon


def test_terms_from_file_skip_blanks_and_comments(tmp_path):
    path = tmp_path / ".anon-terms"
    path.write_text("# names\nAlice\n\nalice-lab\n", encoding="utf-8")
    assert anon.load_terms([], path) == ["Alice", "alice-lab"]
    assert anon.load_terms(["Bob"], path) == ["Bob"]
    with pytest.raises(SystemExit):
        anon.load_terms([], tmp_path / "missing")


def test_scan_finds_terms_in_text_names_and_zip_members(tmp_path):
    (tmp_path / "a.md").write_text("By ALICE at alice-lab.", encoding="utf-8")
    (tmp_path / "clean.md").write_text("nothing here", encoding="utf-8")
    with zipfile.ZipFile(tmp_path / "calls.zip", "w") as z:
        z.writestr("calls/x.json", '{"user": "alice"}')
    found = anon.scan(sorted(tmp_path.iterdir()), ["alice", "alice-lab"])
    assert found[tmp_path / "a.md"] == {"alice": 1, "alice-lab": 1}  # longest term wins
    assert found[tmp_path / "calls.zip"] == {"alice": 1}
    assert tmp_path / "clean.md" not in found
