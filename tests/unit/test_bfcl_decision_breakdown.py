import gzip
import json

import pytest

from tools.bfcl_recovery_v1.decision_breakdown import OUTPUT, SNAPSHOT, summarize


def test_bfcl_decision_breakdown_matches_committed_evidence():
    breakdown = summarize(SNAPSHOT)
    assert breakdown == json.loads(OUTPUT.read_bytes())
    committed = json.loads(OUTPUT.with_name("bfcl_evaluation_v1.json").read_bytes())
    assert breakdown["source"]["archive_sha256"] == committed["archive"]["sha256"]
    for arm, expected in {
        "original": ((0, 11, 0, 1), (17, 11, 2, 22), (183, 8, 13, 36), 20, 5),
        "structured": ((0, 23, 0, 9), (31, 21, 9, 28), (143, 9, 11, 20), 35, 2),
    }.items():
        result = breakdown["arms"][arm]
        assert result["exposed_recoverable_episodes"] == 304
        for route, counts in zip(("mandatory", "optional", "kept_7b"), expected[:3], strict=True):
            cell = result["cross_tab"][route]
            columns = ("both_succeed", "14b_only", "7b_only", "both_fail")
            assert tuple(cell[key] for key in columns) == counts
        assert result["gate_vs_7b"]["net_successes"] == expected[3]
        assert result["gate_vs_always_14b"]["net_successes"] == expected[4]


def test_bfcl_decision_breakdown_rejects_changed_snapshot(tmp_path):
    snapshot = tmp_path / SNAPSHOT.name
    snapshot.write_bytes(gzip.compress(gzip.decompress(SNAPSHOT.read_bytes()) + b" "))
    sidecar = SNAPSHOT.with_suffix(".gz.sha256")
    (tmp_path / sidecar.name).write_bytes(sidecar.read_bytes())
    with pytest.raises(ValueError, match="Replay JSON SHA-256"):
        summarize(snapshot)
