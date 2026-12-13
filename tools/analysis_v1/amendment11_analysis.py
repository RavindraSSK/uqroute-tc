"""Registered Amendment 11 analysis (CPU): a fallback that re-plans without the small model's call.

docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_11_REPLAN_FALLBACK.md, tag prereg-amendment-11.
Written before the held-out rows were committed. Each of the 312 exposed episodes of
A.BFCL.original is paired with its Amendment 11 row; 2,000 paired group-bootstrap draws (seed 42)
over the registered group list (every group of the committed A.BFCL.original rows) resample both.
Rates are fault-macro averages, as in the registered Pair A analysis.

  H11a (primary)  rescuable share with the replan fallback minus rescuable share with the history
                  fallback (committed Pair A rows), same episodes: 95% interval above zero
  H11b            gate - matched random with the replan fallback: 95% interval above zero
  descriptive     every policy with the replan fallback; always-fallback replan minus history;
                  oracle - matched random and capture; split by first-call correctness (the
                  committed Pair A repair outcome under a transient rate limit); per fault
  checks          small outcome and gate route equal the committed Pair A rows in every episode
                  (else the run is invalid); one replan response per case (checks.json)
"""

import argparse
import json
import math
from collections import Counter
from pathlib import Path

from tools.analysis_v1.cost_analysis import bootstrap
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import RECOVERABLE, TERMINAL
from tools.modal_runner.dev_plan import verified_digest

ROOT = run.ROOT
A = ROOT / "docs/evidence/amendment6/eval/A"
A11 = ROOT / "docs/evidence/amendment11/eval"
ARM = "original"
POLICIES = ("small", "fallback", "gate", "matched_random", "repair", "hybrid", "oracle")


def macro(records, value):
    """Fault-macro mean: the mean over faults of each fault's mean."""
    by_fault = {}
    for r in records:
        by_fault.setdefault(r["fault"], []).append(value(r))
    if not by_fault:
        return None
    return sum(sum(v) / len(v) for v in by_fault.values()) / len(by_fault)


def paired(row_a, row_11):
    """One episode with the history fallback (Pair A) and the replan fallback (Amendment 11)."""
    pa, p11 = row_a["policies"], row_11["policies"]
    small = float(pa["small"]["success"])
    record = {"group": row_a["group"], "case_id": row_a["case_id"], "fault": row_a["fault"],
              "small": small, "hist_fallback": float(pa["fallback"]["success"]),
              "hist_rescuable": float(not small and pa["fallback"]["success"])}
    for name in POLICIES:
        record[name] = float(p11[name]["success"])
    record["rescuable"] = float(not small and p11["fallback"]["success"])
    return record


def load(folder_a=A, folder_11=A11, rows_a_name="bfcl-rows.json"):
    verified_digest(folder_a / rows_a_name)
    for name in ("transient-rows.json", "checks.json"):
        verified_digest(folder_11 / name)
    rows_a = run.read(folder_a / rows_a_name)
    rows_11 = run.read(folder_11 / "transient-rows.json")
    checks = run.read(folder_11 / "checks.json")
    if not checks["construction"]["valid"]:
        raise ValueError("A replan response was not reused for its case: the run is invalid.")
    groups = {r["group"] for r in rows_a}
    a = {(r["case_id"], r["fault"]): r for r in rows_a
         if r["arm"] == ARM and r["exposed"] and r["fault"] != TERMINAL}
    b = {(r["case_id"], r["fault"]): r for r in rows_11 if r["exposed"]}
    if {r["arm"] for r in rows_11} != {ARM} or {f for _, f in b} != set(RECOVERABLE):
        raise ValueError("The Amendment 11 rows hold another arm or fault.")
    if set(a) != set(b):
        raise ValueError("Pair A and Amendment 11 exposed different episodes.")
    mismatched = sorted(
        f"{case}/{fault}" for case, fault in a
        if a[case, fault]["policies"]["small"]["success"]
        != b[case, fault]["policies"]["small"]["success"]
        or a[case, fault]["route"] != b[case, fault]["route"]
    )
    if mismatched:
        raise ValueError(f"Small outcome or gate route differs from Pair A: {mismatched[:5]}.")
    first_correct = {r["case_id"]: bool(r["policies"]["repair"]["success"]) for r in a.values()
                     if r["fault"] == "rate_limit"}
    records = [paired(a[key], b[key]) | {"first_correct": first_correct[key[0]]}
               for key in sorted(a)]
    return records, groups, checks, rows_11


def metrics(records):
    m = {
        "H11a.rescuable_replan_minus_history": macro(
            records, lambda r: r["rescuable"] - r["hist_rescuable"]),
        "history.rescuable": macro(records, lambda r: r["hist_rescuable"]),
        "history.fallback": macro(records, lambda r: r["hist_fallback"]),
        "fallback_replan_minus_history": macro(
            records, lambda r: r["fallback"] - r["hist_fallback"]),
    }
    for label, subset in (("all", records),
                          ("correct_first", [r for r in records if r["first_correct"]]),
                          ("wrong_first", [r for r in records if not r["first_correct"]])):
        for name in (*POLICIES, "rescuable", "hist_rescuable", "hist_fallback"):
            m[f"{label}.{name}"] = macro(subset, lambda r, n=name: r[n])
        m[f"{label}.gate_minus_random"] = macro(subset, lambda r: r["gate"] - r["matched_random"])
        m[f"{label}.oracle_minus_random"] = macro(
            subset, lambda r: r["oracle"] - r["matched_random"])
    head = m["all.oracle_minus_random"]
    m["all.capture"] = m["all.gate_minus_random"] / head if head else None
    return m


def supported(stat):
    return stat["ci95"] is not None and stat["ci95"][0] > 0


def counts(records):
    out = {"episodes": len(records)}
    for label, subset in (("correct_first", [r for r in records if r["first_correct"]]),
                          ("wrong_first", [r for r in records if not r["first_correct"]])):
        out[label] = {name: int(sum(r[name] for r in subset))
                      for name in (*POLICIES, "rescuable", "hist_rescuable", "hist_fallback")}
        out[label]["episodes"] = len(subset)
    out["by_fault"] = {
        fault: {name: int(sum(r[name] for r in records if r["fault"] == fault))
                for name in ("small", "fallback", "hist_fallback", "rescuable", "hist_rescuable",
                             "gate")}
        for fault in RECOVERABLE
    }
    return out


def replan_cases(records):
    """The replan call's success per case: one call per case, so it should agree across faults."""
    by_case = {}
    for r in records:
        by_case.setdefault(r["case_id"], set()).add(r["fallback"])
    tally = Counter("succeeds" if v == {1.0} else "fails" if v == {0.0} else "differs by fault"
                    for v in by_case.values())
    return {"cases": len(by_case), **dict(sorted(tally.items()))}


def analyse(folder_a=A, folder_11=A11, **names):
    records, groups, checks, _ = load(folder_a, folder_11, **names)
    stats = bootstrap(records, metrics, groups)
    return {
        "registration": "docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_11_REPLAN_FALLBACK.md",
        "status": "registered analysis (H11a primary, H11b); the rest descriptive",
        "checks": checks | {"small_and_route_match_pair_a": True},
        "counts": counts(records), "replan_cases": replan_cases(records), "metrics": stats,
        "decisions": {
            "H11a_primary": {"supported": supported(stats["H11a.rescuable_replan_minus_history"])},
            "H11b": {"supported": supported(stats["all.gate_minus_random"])},
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "docs/evidence/amendment11/analysis.json"
    )
    args = parser.parse_args()
    result = analyse()
    run.write_evidence(args.output, result)
    print(json.dumps({"counts": result["counts"], "replan_cases": result["replan_cases"]},
                     indent=1))
    for key, s in result["metrics"].items():
        if s["estimate"] is None:
            continue
        lo, hi = s["ci95"] or (math.nan, math.nan)
        scale = 1 if key.endswith("capture") else 100
        print(f"  {key:40s} {scale * s['estimate']:+8.2f}  [{scale * lo:+.2f}, {scale * hi:+.2f}]")
    print(result["decisions"])


if __name__ == "__main__":
    main()
