import pytest

from tools.analysis_v1 import first_call as fc
from tools.bfcl_recovery_v1.simulator import RECOVERABLE


def row(group, fault, correct_first, **success):
    base = dict.fromkeys(fc.POLICIES, 0)
    base |= success
    policies = {p: {"success": v} for p, v in base.items()}
    policies["repair"] = {
        "success": correct_first,
        "tool_attempts": 1,
        "model_calls": {"small_retry": 0, "fallback": 0},
    }
    return {
        "group": group,
        "fault": fault,
        "arm": "original",
        "exposed": True,
        "case_id": group,
        "policies": policies,
    }


def test_episodes_label_first_call_and_rule():
    rows = [
        row("g", "adversarial_error", True, small=0, fallback=1, gate=1),
        row("g", "timeout", False, small=1, fallback=0, gate=0),
    ]
    adv, timeout = fc.episodes(rows, "original")
    assert adv["correct_first"] and adv["fault_rule"] == 1.0
    assert not timeout["correct_first"] and timeout["fault_rule"] == 1.0
    assert timeout["broken"] == 1.0


def test_repair_must_be_a_lone_resend():
    bad = row("g", "timeout", True)
    bad["policies"]["repair"]["model_calls"]["fallback"] = 1
    with pytest.raises(ValueError):
        fc.episodes([bad], "original")


def test_metrics_need_both_strata():
    records = fc.episodes([row("g", f, True, small=1, gate=1) for f in RECOVERABLE], "original")
    assert fc.metrics(records) == {}


def test_committed_split():
    result = fc.analyse()
    a = result["arms"]["A.original"]["counts"]
    assert (a["episodes"], a["correct_first"]) == (312, 236)
    assert a["wrong_first_fixed_by_fallback"] == 4
    assert "B.original" not in result["arms"]
