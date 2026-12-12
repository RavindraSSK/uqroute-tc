"""First-call split and a fault-type baseline (CPU, exploratory).

Not preregistered; written after every result was known, in answer to one design question: every
transient fault in this testbed is recovered by re-sending the first call, so does escalation ever
fix a wrong first call, or does it only restore a correct one that the small model abandoned?

First-call correctness. Rule repair sends exactly the first call (with any injected schema change
undone) and makes no model call. In the transient setting the fault clears after one failure, so
repair succeeds if and only if the first call was correct. The script checks that every repair is
a single tool attempt with no model call, and uses its success as the label. Pair B's persistent
faults fail once more on an exact repeat, which breaks this equivalence, so Pair B is left out.

Per transient arm (the original study, Pairs A and C), over exposed recoverable episodes:
  share_correct_first       episodes whose first call was correct
  correct.* / wrong.*       success of each policy within that stratum (episode mean)
  correct.gate_minus_random gate - matched random among correct first calls (paired bootstrap)
  wrong.fallback            how often the fallback fixes a wrong first call
  broken_by_gate            correct small retries that the gate replaced with a wrong fallback call
And one baseline that needs no model signal: refer only adversarial-error retries (25% of
episodes), compared with the gate on the registered fault-macro endpoint (paired bootstrap).
"""

import argparse
from pathlib import Path

from tools.analysis_v1.cost_analysis import bootstrap, macro
from tools.analysis_v1.cross_study import original_archive
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import TERMINAL
from tools.modal_runner.dev_plan import verified_digest

EVIDENCE = run.ROOT / "docs/evidence"
POLICIES = ("small", "fallback", "gate", "matched_random", "repair", "hybrid", "oracle")
RUNS = (
    ("original", None, ("original", "structured")),
    ("A", "amendment6/eval/A", ("original", "structured")),
    ("C", "amendment7/eval/C", ("original", "structured")),
)


def episodes(rows, arm):
    out = []
    for r in rows:
        if r["arm"] != arm or not r["exposed"] or r["fault"] == TERMINAL:
            continue
        repair = r["policies"]["repair"]
        calls = repair["model_calls"]
        if repair["tool_attempts"] != 1 or calls["small_retry"] or calls["fallback"]:
            raise ValueError(f"{r['case_id']} {r['fault']}: repair is not a lone re-send")
        record = {
            "group": r["group"],
            "fault": r["fault"],
            "correct_first": bool(repair["success"]),
        }
        record |= {p: float(r["policies"][p]["success"]) for p in POLICIES}
        record["fault_rule"] = (
            record["fallback"] if r["fault"] == "adversarial_error" else record["small"]
        )
        record["broken"] = float(record["small"] == 1.0 and record["gate"] == 0.0)
        out.append(record)
    return out


def mean(records, key):
    return sum(r[key] for r in records) / len(records) if records else None


def metrics(records):
    correct = [r for r in records if r["correct_first"]]
    wrong = [r for r in records if not r["correct_first"]]
    if not correct or not wrong:
        return {}
    out = {"share_correct_first": len(correct) / len(records)}
    for name, stratum in (("correct", correct), ("wrong", wrong)):
        for p in ("small", "fallback", "gate", "matched_random", "oracle"):
            out[f"{name}.{p}"] = mean(stratum, p)
    out["correct.gate_minus_random"] = out["correct.gate"] - out["correct.matched_random"]
    out["broken_by_gate"] = mean(records, "broken")
    gate = macro(records, lambda r: r["gate"])
    rule = macro(records, lambda r: r["fault_rule"])
    if gate is None or rule is None:
        return {}
    out |= {"fault_rule.success": rule, "fault_rule_minus_gate": rule - gate}
    return out


def counts(records):
    correct = [r for r in records if r["correct_first"]]
    wrong = [r for r in records if not r["correct_first"]]
    return {
        "episodes": len(records),
        "correct_first": len(correct),
        "correct_first_kept_by_small": int(sum(r["small"] for r in correct)),
        "correct_first_restored_by_fallback": int(
            sum(r["fallback"] for r in correct if not r["small"])
        ),
        "wrong_first_fixed_by_fallback": int(sum(r["fallback"] for r in wrong)),
        "wrong_first_fixed_by_small": int(sum(r["small"] for r in wrong)),
        "broken_by_gate": int(sum(r["broken"] for r in records)),
        "fault_rule_referrals": sum(r["fault"] == "adversarial_error" for r in records),
    }


def load(study, folder):
    if folder is None:
        return original_archive()[1]
    path = EVIDENCE / folder / "bfcl-rows.json"
    verified_digest(path)
    return run.read(path)


def analyse():
    result = {
        "status": "exploratory (not preregistered; written after every result was known)",
        "first_call_label": "rule repair success (a lone re-send of the first call)",
        "bootstrap": {"draws": 2000, "seed": 42, "groups": "registered group list"},
        "excluded": "Pair B: persistent faults fail once more on an exact repeat",
        "arms": {},
    }
    for study, folder, arms in RUNS:
        rows = load(study, folder)
        groups = {r["group"] for r in rows}
        for arm in arms:
            records = episodes(rows, arm)
            result["arms"][f"{study}.{arm}"] = {
                "counts": counts(records),
                "intervals": bootstrap(records, metrics, groups),
            }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=EVIDENCE / "exploratory/first_call.json")
    args = parser.parse_args()
    result = analyse()
    run.write_evidence(args.output, result)
    for key, arm in result["arms"].items():
        c, m = arm["counts"], arm["intervals"]
        print(
            f"{key:20s} correct first {c['correct_first']}/{c['episodes']}; kept by small "
            f"{c['correct_first_kept_by_small']}, restored by fallback "
            f"{c['correct_first_restored_by_fallback']}; wrong first fixed by fallback "
            f"{c['wrong_first_fixed_by_fallback']}, by small {c['wrong_first_fixed_by_small']}; "
            f"broken {c['broken_by_gate']}\n    gate-random among correct first "
            f"{show(m['correct.gate_minus_random'])}; fault rule - gate "
            f"{show(m['fault_rule_minus_gate'])}"
        )


def show(value):
    lo, hi = value["ci95"]
    return f"{100 * value['estimate']:+.2f} [{100 * lo:+.2f}, {100 * hi:+.2f}]"


if __name__ == "__main__":
    main()
