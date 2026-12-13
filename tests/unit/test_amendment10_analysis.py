"""Amendment 10 analysis: H10a compares the unstated fault with Amendment 9 on the same cases."""

from tools.analysis_v1 import amendment10_analysis as an
from tools.bfcl_recovery_v1.simulator import digest


def record(source, group, small, fallback, gate, random, first_correct=True, nll=0.1):
    return {"source": source, "group": group, "case_id": group, "small": small,
            "fallback": fallback, "gate": gate, "matched_random": random, "repair": 0.0,
            "hybrid": gate, "oracle": float(small or fallback),
            "rescuable": float(not small and fallback), "first_correct": first_correct,
            "nll": nll}


def test_h10a_is_unstated_share_minus_amendment9_share():
    a9 = [record("A9", "g1", 1.0, 1.0, 1.0, 1.0), record("A9", "g2", 0.0, 0.0, 0.0, 0.0)]
    a10 = [record("A10", "g1", 0.0, 1.0, 1.0, 0.5, nll=0.9),
           record("A10", "g2", 0.0, 0.0, 0.0, 0.0, first_correct=False, nll=0.2)]
    m = an.metrics(a9 + a10)
    assert m["A9.rescuable"] == 0.0 and m["all.rescuable"] == 0.5
    assert m["H10a.rescuable_A10_minus_A9"] == 0.5
    assert m["all.gate_minus_random"] == 0.25
    assert m["all.small_minus_A9_small"] == -0.5


def test_renamed_argument_is_recovered_from_the_row():
    new = "arg_" + digest(b"change:amount")[:6]
    row = {"case_id": "c", "effective_initial": {"tool_name": "change",
                                                 "args": {"amount": 3, "commit": True}},
           "error": {"details": {"updated_schema": {"parameters": {"properties": {
               new: {"type": "integer"}, "commit": {"type": "boolean"}}}}}}}
    assert an.renamed_argument(row) == ("amount", new)
