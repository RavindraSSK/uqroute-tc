"""Registered Amendment 7 analysis (CPU): Pair A versus Pair C (stronger fallback).

docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_7_STRONGER_FALLBACK.md, tag prereg-amendment-7.
Pairs A and C share every Qwen3-8B request, so gate routes, small-retry outcomes and
matched-random probabilities are identical; the analysis checks this and then pairs each
episode across the two runs. Fault-macro rates over exposed recoverable episodes; 2,000 paired
group-bootstrap draws (seed 42) over the same group list as the registered intervals, with the
same draws for both pairs.

  H7c (primary)  C, BFCL original: small fails and fallback succeeds on at most 2 rate_limit
                 and at most 2 timeout episodes
  H7a            rescuable share C - A: 95% interval above zero
  H7b            (gate - matched random) C - A: 95% interval above zero; also C alone
  manipulation   always-fallback success C - A (descriptive)
"""

import argparse
from collections import Counter
from pathlib import Path

from tools.analysis_v1.cost_analysis import bootstrap, macro
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import RECOVERABLE, TERMINAL
from tools.modal_runner.dev_plan import verified_digest

ROOT = run.ROOT
A = ROOT / "docs/evidence/amendment6/eval/A"
C = ROOT / "docs/evidence/amendment7/eval/C"
TRANSIENT_LIMIT = 2
ARMS = ("original", "structured")


def load(folder):
    for name in ("bfcl-rows.json", "bfcl-summary.json", "toolmisusebench-summary.json"):
        verified_digest(folder / name)
    return {
        name: run.read(folder / name)
        for name in ("bfcl-rows.json", "bfcl-summary.json", "toolmisusebench-summary.json")
    }


def paired(rows_a, rows_c, arm):
    """One record per exposed recoverable episode, with both pairs' outcomes."""

    def index(rows):
        return {
            (r["case_id"], r["fault"]): r
            for r in rows
            if r["arm"] == arm and r["exposed"] and r["fault"] != TERMINAL
        }

    a, c = index(rows_a), index(rows_c)
    if set(a) != set(c):
        raise ValueError(f"{arm}: the two runs expose different episodes.")
    records = []
    for key in sorted(a):
        ra, rc = a[key], c[key]
        pa, pc = ra["policies"], rc["policies"]
        if (ra["route"], ra["group"]) != (rc["route"], rc["group"]) or pa["small"]["success"] != pc[
            "small"
        ]["success"]:
            raise ValueError(f"{arm} {key}: small-model routing differs between pairs.")
        if (
            pa["matched_random"]["fallback_probability"]
            != pc["matched_random"]["fallback_probability"]
        ):
            raise ValueError(f"{arm} {key}: matched-random probability differs between pairs.")
        small = float(pa["small"]["success"])
        records.append(
            {
                "group": ra["group"],
                "fault": ra["fault"],
                "case_id": ra["case_id"],
                "small": small,
                **{
                    f"{name}_{pair}": float(p[name]["success"])
                    for pair, p in (("A", pa), ("C", pc))
                    for name in ("fallback", "gate", "matched_random", "hybrid", "repair")
                },
                "rescuable_A": float(not small and pa["fallback"]["success"]),
                "rescuable_C": float(not small and pc["fallback"]["success"]),
            }
        )
    return records


def metrics(records):
    m = {"small": macro(records, lambda r: r["small"])}
    for pair in ("A", "C"):
        for name in ("fallback", "gate", "matched_random", "hybrid", "repair", "rescuable"):
            m[f"{name}.{pair}"] = macro(records, lambda r, k=f"{name}_{pair}": r[k])
        m[f"gate_minus_random.{pair}"] = macro(
            records, lambda r, p=pair: r[f"gate_{p}"] - r[f"matched_random_{p}"]
        )
        m[f"hybrid_minus_gate.{pair}"] = macro(
            records, lambda r, p=pair: r[f"hybrid_{p}"] - r[f"gate_{p}"]
        )
    m["manipulation.fallback_C_minus_A"] = m["fallback.C"] - m["fallback.A"]
    m["H7a.rescuable_C_minus_A"] = m["rescuable.C"] - m["rescuable.A"]
    m["H7b.gain_C_minus_A"] = m["gate_minus_random.C"] - m["gate_minus_random.A"]
    return m


def counts(records):
    out = {}
    for pair in ("A", "C"):
        per_fault = Counter()
        for r in records:
            per_fault[r["fault"]] += int(r[f"rescuable_{pair}"])
        out[pair] = {fault: per_fault[fault] for fault in RECOVERABLE}
    out["small_failures"] = {
        f: sum(1 for r in records if r["fault"] == f and not r["small"]) for f in RECOVERABLE
    }
    return out


def supported(interval):
    return interval is not None and interval[0] > 0


def analyse():
    a, c = load(A), load(C)
    groups = {r["group"] for r in a["bfcl-rows.json"]}
    result = {
        "registration": "docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_7_STRONGER_FALLBACK.md",
        "arms": {},
    }
    for arm in ARMS:
        records = paired(a["bfcl-rows.json"], c["bfcl-rows.json"], arm)
        stats = bootstrap(records, metrics, groups)
        saved = c["bfcl-summary.json"]["paired_primary_intervals"][f"{arm}:gate-matched_random"][
            "overall"
        ]
        if abs(saved["difference"] - stats["gate_minus_random.C"]["estimate"]) > 1e-12:
            raise ValueError(f"{arm}: recomputed C gain differs from the saved summary.")
        result["arms"][arm] = {
            "episodes": len(records),
            "metrics": stats,
            "rescuable_counts": counts(records),
            "registered_C_gate_minus_random": saved,
        }
    primary = result["arms"]["original"]
    transient = {f: primary["rescuable_counts"]["C"][f] for f in ("rate_limit", "timeout")}
    m = primary["metrics"]
    result["decisions"] = {
        "H7c_primary": {
            "counts": transient,
            "limit_per_fault": TRANSIENT_LIMIT,
            "supported": all(v <= TRANSIENT_LIMIT for v in transient.values()),
        },
        "H7a": {"supported": supported(m["H7a.rescuable_C_minus_A"]["ci95"])},
        "H7b": {"supported": supported(m["H7b.gain_C_minus_A"]["ci95"])},
        "H7b_alone": {
            "supported": supported(primary["registered_C_gate_minus_random"]["interval"])
        },
        "manipulation_positive": supported(m["manipulation.fallback_C_minus_A"]["ci95"]),
    }
    result["toolmisusebench"] = {
        "A": a["toolmisusebench-summary.json"]["policies"],
        "C": c["toolmisusebench-summary.json"]["policies"],
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "docs/evidence/amendment7/analysis.json"
    )
    args = parser.parse_args()
    result = analyse()
    run.write_evidence(args.output, result)
    for arm, value in result["arms"].items():
        print(arm, value["rescuable_counts"])
        for key in (
            "small",
            "fallback.A",
            "fallback.C",
            "gate.A",
            "gate.C",
            "matched_random.C",
            "rescuable.A",
            "rescuable.C",
            "gate_minus_random.A",
            "gate_minus_random.C",
            "manipulation.fallback_C_minus_A",
            "H7a.rescuable_C_minus_A",
            "H7b.gain_C_minus_A",
            "hybrid.C",
            "hybrid_minus_gate.C",
        ):
            s = value["metrics"][key]
            print(
                f"  {key:34s} {100 * s['estimate']:+7.2f}  [{100 * s['ci95'][0]:+.2f}, {100 * s['ci95'][1]:+.2f}]"
            )
    print(result["decisions"])
    print(
        {
            k: {p: v["success_rate"] for p, v in d.items()}
            for k, d in result["toolmisusebench"].items()
        }
    )


if __name__ == "__main__":
    main()
