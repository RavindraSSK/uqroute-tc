import pytest

from tools.analysis_v1 import amendment7_analysis as a7
from tools.bfcl_recovery_v1.simulator import RECOVERABLE


def row(case, fault, small, fallback, route="optional", p=0.5, arm="original"):
    gate = fallback if route != "small" else small
    pol = {
        "small": {"success": small},
        "fallback": {"success": fallback},
        "gate": {"success": gate},
        "matched_random": {"success": p * fallback + (1 - p) * small, "fallback_probability": p},
        "hybrid": {"success": True},
        "repair": {"success": False},
    }
    return {
        "case_id": case,
        "group": case,
        "fault": fault,
        "arm": arm,
        "exposed": True,
        "route": route,
        "policies": pol,
    }


def test_pairing_requires_identical_small_side():
    a = [row("c1", "timeout", False, False)]
    with pytest.raises(ValueError, match="routing differs"):
        a7.paired(a, [row("c1", "timeout", True, False)], "original")
    with pytest.raises(ValueError, match="different episodes"):
        a7.paired(a, [row("c2", "timeout", False, False)], "original")
    with pytest.raises(ValueError, match="probability differs"):
        a7.paired(a, [row("c1", "timeout", False, False, p=0.25)], "original")


def test_metrics_and_counts_follow_the_registration():
    a, c = [], []
    for i, fault in enumerate(RECOVERABLE):
        a.append(row(f"a{i}", fault, False, True))  # rescuable in A only
        c.append(row(f"a{i}", fault, False, False))
        a.append(row(f"b{i}", fault, True, True, route="small"))
        c.append(row(f"b{i}", fault, True, True, route="small"))
    records = a7.paired(a, c, "original")
    m = a7.metrics(records)
    assert m["rescuable.A"] == pytest.approx(0.5) and m["rescuable.C"] == 0
    assert m["H7a.rescuable_C_minus_A"] == pytest.approx(-0.5)
    assert m["manipulation.fallback_C_minus_A"] == pytest.approx(-0.5)
    assert m["gate_minus_random.A"] == pytest.approx(0.25) and m["gate_minus_random.C"] == 0
    counts = a7.counts(records)
    assert counts["A"] == dict.fromkeys(RECOVERABLE, 1) and counts["C"] == dict.fromkeys(
        RECOVERABLE, 0
    )
    assert counts["small_failures"] == dict.fromkeys(RECOVERABLE, 1)
    assert a7.supported([0.1, 0.2]) and not a7.supported([-0.1, 0.2]) and not a7.supported(None)
