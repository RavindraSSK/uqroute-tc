"""Amendment 9 analysis: H9a compares one new fault with Pair A's fault-macro rescuable share."""

from tools.analysis_v1 import amendment9_analysis as an
from tools.bfcl_recovery_v1.simulator import CHANGED, RECOVERABLE


def record(source, fault, group, small, fallback, gate, random, first_correct=True, nll=0.1):
    return {"source": source, "fault": fault, "group": group, "case_id": group, "small": small,
            "fallback": fallback, "gate": gate, "matched_random": random, "repair": 0.0,
            "hybrid": gate, "oracle": float(small or fallback),
            "rescuable": float(not small and fallback), "first_correct": first_correct,
            "nll": nll}


def test_h9a_is_new_fault_share_minus_pair_a_fault_macro():
    a = [record("A", fault, "g1", 1.0, 1.0, 1.0, 1.0) for fault in RECOVERABLE]
    a[0] = record("A", RECOVERABLE[0], "g1", 0.0, 1.0, 1.0, 0.5)  # one of four faults rescuable
    a9 = [record("A9", CHANGED, "g1", 0.0, 1.0, 1.0, 0.25, nll=0.9),
          record("A9", CHANGED, "g2", 1.0, 1.0, 1.0, 1.0, first_correct=False, nll=0.1)]
    m = an.metrics(a + a9)
    assert m["rescuable.A"] == 0.25 and m["all.rescuable"] == 0.5
    assert m["H9a.rescuable_A9_minus_A"] == 0.25
    assert m["all.gate_minus_random"] == 0.375
    assert m["correct_first.rescuable"] == 1.0 and m["wrong_first.rescuable"] == 0.0
    assert m["all.auroc"] == 1.0


def test_supported_needs_lower_bound_above_zero():
    assert an.supported({"ci95": [0.01, 0.2]})
    assert not an.supported({"ci95": [0.0, 0.2]}) and not an.supported({"ci95": None})
