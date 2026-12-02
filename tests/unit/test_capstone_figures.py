import subprocess
import sys
from pathlib import Path

import pytest


def test_capstone_figures_render_from_committed_evidence(tmp_path):
    pytest.importorskip("matplotlib")
    repo = Path(__file__).resolve().parents[2]
    script = repo / "paper" / "capstone_report" / "make_figures.py"
    output = tmp_path / "figures"

    subprocess.run(
        [sys.executable, str(script), "--output-dir", str(output)],
        check=True,
        cwd=tmp_path,
        timeout=60,
    )

    for stem in ("gate_vs_matched_random", "bfcl_policy_tradeoff"):
        assert (output / f"{stem}.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        assert (output / f"{stem}.pdf").read_bytes().startswith(b"%PDF-")
