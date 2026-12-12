import pytest

from tools.analysis_v1 import power
from tools.bfcl_recovery_v1.simulator import RECOVERABLE


def test_power_summary_formula():
    out = power.power_summary(0.01, 0.005, 100)
    assert out["mde80"] == pytest.approx((1.959964 + 0.841621) * 0.005, rel=1e-5)
    assert out["mde90"] > out["mde80"]
    assert out["groups_for_observed"] == pytest.approx(100 * (out["mde80"] / 0.01) ** 2)
    assert power.power_summary(-0.01, 0.005, 100)["groups_for_observed"] is None


def row(group, fault, gate, random):
    return {
        "group": group,
        "fault": fault,
        "arm": "original",
        "exposed": True,
        "policies": {"gate": {"success": gate}, "matched_random": {"success": random}},
    }


def test_draws_are_fault_macro_and_deterministic():
    rows = [
        row(f"g{i}", f, 1.0 if f == RECOVERABLE[0] else 0.0, 0.0)
        for i in range(10)
        for f in RECOVERABLE
    ]
    point, values, groups = power.draws(
        rows, "original", "gate", "matched_random", {"draws": 50, "seed": 42}
    )
    assert point == pytest.approx(1 / len(RECOVERABLE))
    assert groups == 10 and len(values) == 50
    assert (
        values
        == power.draws(rows, "original", "gate", "matched_random", {"draws": 50, "seed": 42})[1]
    )


def test_committed_panel_reproduces_registered_intervals():
    result = power.analyse()
    a = result["studies"]["A"]["original:gate-matched_random"]
    assert a["exposed_groups"] == 77 and a["draws"] == 2000
    assert 0.015 < a["mde80"] < 0.025
    assert result["studies"]["original"]["original:gate-matched_random"]["draws"] == 2000
