import pytest

from tools.analysis_v1 import rescuability as rs
from tools.bfcl_recovery_v1.simulator import RECOVERABLE

FIRST = {"tool_name": "ls", "args": {"a": True}}
OTHER = {"tool_name": "pwd", "args": {}}


def row(group, fault, route, repeats, small, fallback):
    return {
        "group": group,
        "fault": fault,
        "arm": "original",
        "exposed": True,
        "route": route,
        "effective_initial": FIRST,
        "policies": {
            "small": {"success": small, "actions": [FIRST if repeats else OTHER]},
            "fallback": {"success": fallback},
            "matched_random": {"success": 0.5},
        },
    }


def test_repeat_feature_and_rules():
    rows = []
    for i in range(40):
        fault = RECOVERABLE[i % 4]
        repeats = i % 2 == 0
        # repeated calls are never rescued; changed calls are rescued
        rows.append(row(f"g{i}", fault, "optional", repeats, False, not repeats))
    rows.append(row("m", RECOVERABLE[0], "mandatory", True, False, True))
    records = rs.with_policies(rs.episodes(rows))
    assert sum(e["repeats"] for e in records) == 21
    by_repeat = {e["repeats"]: e for e in records if e["route"] == "optional"}
    assert (
        by_repeat[True]["refer"]["repeat_rule"] == 0
        and by_repeat[False]["refer"]["repeat_rule"] == 1
    )
    assert all(e["refer"]["gate"] == 1 for e in records)
    mandatory = [e for e in records if e["route"] == "mandatory"][0]
    assert mandatory["refer"]["cell_rule"] == mandatory["refer"]["repeat_rule"] == 1
    # cross-validated cells learn the same split here
    assert all(
        e["refer"]["cell_rule"] == (0 if e["repeats"] else 1)
        for e in records
        if e["route"] == "optional"
    )
    m = rs.metrics(records)
    assert m["repeat_rule_minus_gate.success"] == pytest.approx(0)
    assert m["repeat_rule.referral"] < m["gate.referral"]


def test_folds_are_deterministic_and_balanced():
    groups = [f"multi_turn_base_{i}" for i in range(200)]
    counts = [sum(rs.fold(g) == k for g in groups) for k in range(rs.FOLDS)]
    assert [rs.fold(g) for g in groups] == [rs.fold(g) for g in groups]
    assert min(counts) > 25
