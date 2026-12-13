"""Amendment 11 analysis: H11a compares the replan and history fallbacks on the same episodes."""

import pytest

from tools.analysis_v1 import amendment11_analysis as an
from tools.bfcl_recovery_v1 import run


def row(case, fault, small, fallback, route="optional", group=None, repair=True):
    policies = {name: {"success": False} for name in an.POLICIES}
    policies["small"] = {"success": small}
    policies["fallback"] = {"success": fallback}
    policies["repair"] = {"success": repair}
    policies["gate"] = {"success": fallback if route != "small" else small}
    policies["oracle"] = {"success": small or fallback}
    policies["matched_random"] = {"success": 0.5}
    return {"case_id": case, "group": group or case, "fault": fault, "arm": "original",
            "exposed": True, "route": route, "policies": policies}


def write(folder, name, value):
    run.write_evidence(folder / name, value)


@pytest.fixture
def folders(tmp_path):
    a, b = tmp_path / "A", tmp_path / "A11"
    faults = ("schema_drift", "rate_limit", "timeout", "adversarial_error")
    # case c1: wrong first call; history fallback repeats it, replan fixes it
    rows_a = [row("c1", f, False, False, repair=False) for f in faults]
    rows_b = [row("c1", f, False, True, repair=False) for f in faults]
    # case c2: correct first call, small keeps it
    rows_a += [row("c2", f, True, True, route="small") for f in faults]
    rows_b += [row("c2", f, True, True, route="small") for f in faults]
    write(a, "bfcl-rows.json", rows_a)
    write(b, "transient-rows.json", rows_b)
    write(b, "checks.json", {"construction": {"valid": True}})
    return a, b, rows_b


def test_h11a_is_replan_minus_history_rescuable(folders):
    a, b, _ = folders
    records, groups, _, _ = an.load(a, b)
    m = an.metrics(records)
    assert groups == {"c1", "c2"} and len(records) == 8
    assert m["history.rescuable"] == 0.0 and m["all.rescuable"] == 0.5
    assert m["H11a.rescuable_replan_minus_history"] == 0.5
    assert m["wrong_first.fallback"] == 1.0 and m["wrong_first.hist_fallback"] == 0.0
    assert an.replan_cases(records) == {"cases": 2, "succeeds": 2}


def test_a_changed_small_outcome_or_route_invalidates_the_run(folders):
    a, b, rows_b = folders
    rows_b[0]["route"] = "small"
    write(b, "transient-rows.json", rows_b)
    with pytest.raises(ValueError, match="differs from Pair A"):
        an.load(a, b)
