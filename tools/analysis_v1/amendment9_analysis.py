"""Registered Amendment 9 analysis (CPU): a fault that a re-send cannot pass, Pair A.

docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_9_CHANGED_CALL.md, tag prereg-amendment-9. Written
before the held-out rows were committed. 2,000 paired group-bootstrap draws (seed 42) over the
registered group list (every group of the committed A.BFCL.original rows), with the same draws
for the Amendment 9 episodes and the registered Pair A episodes.

  H9a (primary)  rescuable share on interface_change minus the fault-macro rescuable share on
                 A.BFCL.original: 95% interval above zero
  H9b            gate - matched random on interface_change: 95% interval above zero
  descriptive    every policy's success; AUROC of mean retry NLL for small-retry failure;
                 oracle - matched random and capture; all split by first-call correctness
                 (label: the committed Pair A repair outcome under a transient rate limit,
                 a lone re-send)
  check          every exposed re-send failed (checks.json)
"""

import argparse
import json
import math
import zipfile
from pathlib import Path

from tools.analysis_v1.cost_analysis import bootstrap, macro
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import CHANGED, TERMINAL
from tools.modal_runner.dev_plan import verified_digest

ROOT = run.ROOT
A = ROOT / "docs/evidence/amendment6/eval/A"
A9 = ROOT / "docs/evidence/amendment9/eval"
ARM = "original"
POLICIES = ("small", "fallback", "gate", "matched_random", "repair", "hybrid", "oracle")


def mean(records, value):
    values = [value(r) for r in records]
    return sum(values) / len(values) if values else None


def episode(row, source):
    p = row["policies"]
    small = float(p["small"]["success"])
    return {
        "source": source, "group": row["group"], "fault": row["fault"], "case_id": row["case_id"],
        **{name: float(p[name]["success"]) for name in POLICIES},
        "rescuable": float(not small and p["fallback"]["success"]),
    }


def load(folder_a=A, folder_a9=A9, rows_a_name="bfcl-rows.json", archive="A9-calls.zip"):
    verified_digest(folder_a / rows_a_name)
    for name in ("transient-rows.json", "checks.json", archive):
        verified_digest(folder_a9 / name)
    rows_a = run.read(folder_a / rows_a_name)
    rows_a9 = run.read(folder_a9 / "transient-rows.json")
    checks = run.read(folder_a9 / "checks.json")
    if not checks["construction"]["valid"]:
        raise ValueError("A re-send passed: the registered run is invalid.")
    groups = {r["group"] for r in rows_a}
    a = [episode(r, "A") for r in rows_a
         if r["arm"] == ARM and r["exposed"] and r["fault"] != TERMINAL]
    a9 = [episode(r, "A9") for r in rows_a9 if r["exposed"]]
    if {r["fault"] for r in rows_a9} != {CHANGED} or {r["arm"] for r in rows_a9} != {ARM}:
        raise ValueError("The Amendment 9 rows hold another fault or arm.")
    first_correct = {r["case_id"]: bool(r["policies"]["repair"]["success"]) for r in rows_a
                     if r["arm"] == ARM and r["fault"] == "rate_limit" and r["exposed"]}
    for r in a9:
        r["first_correct"] = first_correct[r["case_id"]]
    calls = zipfile.ZipFile(folder_a9 / archive)
    for r in a9:
        name = f"calls/transient/small/{r['case_id']}/{CHANGED}/{ARM}/standard.json"
        response = json.loads(calls.read(name))["response"]
        nll = response["nll"]
        ok = response["action"] is not None and type(nll) in (int, float) and math.isfinite(nll)
        r["nll"] = nll if ok else None
    return a, a9, groups, checks


def auroc(records):
    failed = [r["nll"] for r in records if r["nll"] is not None and not r["small"]]
    passed = [r["nll"] for r in records if r["nll"] is not None and r["small"]]
    if not failed or not passed:
        return None
    wins = sum((f > s) + 0.5 * (f == s) for f in failed for s in passed)
    return wins / (len(failed) * len(passed))


def metrics(records):
    a = [r for r in records if r["source"] == "A"]
    a9 = [r for r in records if r["source"] == "A9"]
    m = {"rescuable.A": macro(a, lambda r: r["rescuable"])}
    for label, subset in (("all", a9), ("correct_first", [r for r in a9 if r["first_correct"]]),
                          ("wrong_first", [r for r in a9 if not r["first_correct"]])):
        for name in (*POLICIES, "rescuable"):
            m[f"{label}.{name}"] = mean(subset, lambda r, n=name: r[n])
        m[f"{label}.gate_minus_random"] = mean(subset, lambda r: r["gate"] - r["matched_random"])
        m[f"{label}.oracle_minus_random"] = mean(
            subset, lambda r: r["oracle"] - r["matched_random"]
        )
        m[f"{label}.hybrid_minus_gate"] = mean(subset, lambda r: r["hybrid"] - r["gate"])
    head = m["all.oracle_minus_random"]
    m["all.capture"] = m["all.gate_minus_random"] / head if head else None
    m["all.auroc"] = auroc(a9)
    m["H9a.rescuable_A9_minus_A"] = (
        None if m["rescuable.A"] is None or m["all.rescuable"] is None
        else m["all.rescuable"] - m["rescuable.A"]
    )
    return m


def supported(stat):
    return stat["ci95"] is not None and stat["ci95"][0] > 0


def counts(a9):
    out = {"exposed": len(a9), "correct_first": sum(r["first_correct"] for r in a9)}
    for label, subset in (("correct_first", [r for r in a9 if r["first_correct"]]),
                          ("wrong_first", [r for r in a9 if not r["first_correct"]])):
        out[label] = {name: int(sum(r[name] for r in subset)) for name in (*POLICIES, "rescuable")}
        out[label]["episodes"] = len(subset)
    return out


def analyse(folder_a=A, folder_a9=A9, **names):
    a, a9, groups, checks = load(folder_a, folder_a9, **names)
    stats = bootstrap(a + a9, metrics, groups)
    return {
        "registration": "docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_9_CHANGED_CALL.md",
        "status": "registered analysis (H9a primary, H9b); the rest descriptive",
        "checks": checks, "counts": counts(a9), "metrics": stats,
        "decisions": {
            "H9a_primary": {"supported": supported(stats["H9a.rescuable_A9_minus_A"])},
            "H9b": {"supported": supported(stats["all.gate_minus_random"])},
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "docs/evidence/amendment9/analysis.json"
    )
    args = parser.parse_args()
    result = analyse()
    run.write_evidence(args.output, result)
    print(json.dumps(result["counts"], indent=1))
    for key, s in result["metrics"].items():
        if s["estimate"] is None:
            continue
        lo, hi = s["ci95"] or (math.nan, math.nan)
        scale = 1 if key.endswith(("auroc", "capture")) else 100
        print(f"  {key:36s} {scale * s['estimate']:+8.2f}  [{scale * lo:+.2f}, {scale * hi:+.2f}]")
    print(result["decisions"])


if __name__ == "__main__":
    main()
