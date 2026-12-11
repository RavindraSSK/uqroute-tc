import pytest

from tools.bfcl_recovery_v1.simulator import RECOVERABLE
from tools.modal_runner import n1_analysis as analysis


def record(group, fault, gate, random, success, nll):
    return {"case_id": group, "group": group, "fault": fault, "gate": gate, "matched_random": random,
            "small_success": success, "nll": nll}


def test_auroc_counts_higher_nll_on_failures_and_ties():
    records = [record("g", "timeout", 1, 1, False, 0.9), record("g", "timeout", 1, 1, True, 0.1),
               record("g", "timeout", 1, 1, True, 0.9), record("g", "timeout", 1, 1, False, None)]
    assert analysis.auroc(records) == pytest.approx((1 + 0.5) / 2)


def test_gate_gain_is_fault_macro():
    records = [record("g", fault, 1.0, 0.5 if fault == "timeout" else 1.0, True, 0.1) for fault in RECOVERABLE]
    assert analysis.gate_gain(records) == pytest.approx(0.5 / len(RECOVERABLE))
    assert analysis.gate_gain(records[:-1]) is None


@pytest.mark.parametrize(("stripped_gate", "decision"), [
    (0.0, "depends_on_error_text"), (1.0, "no_detected_dependence"),
])
def test_primary_decision_rule(stripped_gate, decision):
    by_condition = {"original": [], "stripped": []}
    for group in range(30):
        for fault in RECOVERABLE:
            by_condition["original"].append(record(f"g{group}", fault, 1.0, 0.0, group % 2 == 0, group / 30))
            by_condition["stripped"].append(record(f"g{group}", fault, stripped_gate if group % 3 else 1.0, 0.0,
                                                   group % 2 == 0, group / 30))
    if decision == "no_detected_dependence":
        by_condition["stripped"] = [dict(r, gate=1.0) for r in by_condition["original"]]
    assert analysis.analyse(by_condition)["primary_decision"] == decision
