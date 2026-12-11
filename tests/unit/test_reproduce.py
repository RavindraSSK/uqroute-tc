import hashlib

import pytest

from tools import reproduce


def evidence(tmp_path, files):
    for relative, text in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        digest = hashlib.sha256(text.encode()).hexdigest()
        path.with_suffix(path.suffix + ".sha256").write_text(
            f"{digest}  {path.name}\n", encoding="utf-8"
        )
    return tmp_path


def test_sidecars_strict_by_default(tmp_path, monkeypatch):
    root = evidence(
        tmp_path, {"amendment6/eval/A/rows.json": "{}", "amendment4/allocation.json": "{}"}
    )
    monkeypatch.setattr(reproduce, "EVIDENCE", root)
    checked, tolerated = reproduce.check_sidecars(tolerate_unused=False)
    assert len(checked) == 2 and tolerated == []
    (root / "amendment4/allocation.json").write_text('{"x": 1}', encoding="utf-8")
    with pytest.raises(SystemExit, match="Checksum mismatch"):
        reproduce.check_sidecars(tolerate_unused=False)


def test_mirror_mode_tolerates_only_unused_files(tmp_path, monkeypatch):
    root = evidence(
        tmp_path, {"amendment6/eval/A/rows.json": "{}", "amendment4/allocation.json": "{}"}
    )
    monkeypatch.setattr(reproduce, "EVIDENCE", root)
    (root / "amendment4/allocation.json").write_text('{"x": 1}', encoding="utf-8")
    checked, tolerated = reproduce.check_sidecars(tolerate_unused=True)
    assert [p.name for p in tolerated] == ["allocation.json"]
    (root / "amendment6/eval/A/rows.json").write_text('{"x": 1}', encoding="utf-8")
    with pytest.raises(SystemExit, match="rows.json"):
        reproduce.check_sidecars(tolerate_unused=True)


def test_fetch_wheel_rejects_a_wrong_hash(tmp_path, monkeypatch):
    wheel = tmp_path / "bfcl.whl"
    wheel.write_bytes(b"not the pinned wheel")
    monkeypatch.setattr(reproduce, "WHEEL", wheel)
    with pytest.raises(SystemExit, match="SHA-256"):
        reproduce.fetch_wheel()


def test_markdown_formats_rates_and_intervals():
    gain = {"difference": 0.0094, "interval": [-0.0042, 0.0231]}
    table = {
        "A.BFCL.original": {
            "exposed": 312,
            "rates": {p: 0.5 for p in reproduce.POLICIES},
            "gate_minus_random": gain,
            "hybrid_minus_gate": gain,
        }
    }
    text = reproduce.markdown(table, None)
    assert "| A.BFCL.original | 312 | 50.0 |" in text
    assert "+0.94 [-0.42, +2.31]" in text


def test_shown_handles_paths_outside_the_repository(tmp_path):
    from tools import reproduce

    assert (
        reproduce.shown(reproduce.ROOT / "reproduced" / "main_table.md")
        == "reproduced/main_table.md"
    )
    assert reproduce.shown(tmp_path / "main_table.md") == str(
        (tmp_path / "main_table.md").resolve()
    )
