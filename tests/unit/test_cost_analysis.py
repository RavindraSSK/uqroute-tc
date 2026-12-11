import pytest

from tools.analysis_v1 import cost_analysis as cost
from tools.bfcl_recovery_v1.simulator import RECOVERABLE


def record(fault, nll, small_ok, fallback_ok):
    return {"group": "g", "fault": fault, "nll": nll, "small_ok": small_ok, "fallback_ok": fallback_ok,
            "seconds": {"small": 1.0, "fallback": 2.0}}


def test_gate_at_cutoff_matches_registered_routing_and_random():
    records = [record("timeout", 0.9, 0.0, 1.0), record("timeout", 0.1, 1.0, 0.0),
               record("timeout", None, 0.0, 1.0)]
    out = cost.gate_at_cutoff(records, 0.5)
    # high NLL referred, low NLL kept, missing NLL mandatory
    assert [r["curve_referred"] for r in out] == [1.0, 0.0, 1.0]
    assert [r["curve_gate"] for r in out] == [1.0, 1.0, 1.0]
    # one of two optional retries referred -> p = 0.5; mandatory always referred
    assert [r["curve_random"] for r in out] == [0.5, 0.5, 1.0]
    assert [r["curve_seconds"] for r in out] == [3.0, 1.0, 3.0]


def test_macro_requires_every_fault():
    records = [record(fault, 0.1, 1.0, 0.0) for fault in RECOVERABLE]
    assert cost.macro(records, lambda r: r["small_ok"]) == pytest.approx(1.0)
    assert cost.macro(records[:-1], lambda r: r["small_ok"]) is None
