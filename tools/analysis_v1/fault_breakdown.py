"""Exploratory per-fault breakdown (CPU): where does the gate help, and why not more?

Not preregistered; run after the held-out results were seen. Reported as exploratory.
For each BFCL arm and each recoverable fault, over exposed episodes, it reports:
  rates       primary-endpoint success of every policy (small, fallback, gate, matched random,
              repair, hybrid, oracle)
  anatomy     how the gate's referrals split: small failures, the headroom the fallback could
              rescue, referrals that rescued, referrals in vain, referrals that broke a small
              success, rescuable failures the gate did not refer, and failures of both models
              where the fallback re-issued the failed first call unchanged
  intervals   gate − matched random, gate − fallback and hybrid − gate per fault and fault-macro,
              computed by the registered development_intervals (2,000 group draws, seed 42);
              for Pair A these equal the committed summary
It also picks worked examples from Pair A original by a fixed rule (see examples()).
"""

import argparse
import json
import zipfile
from pathlib import Path

from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.experiment import development_intervals
from tools.bfcl_recovery_v1.simulator import RECOVERABLE, TERMINAL
from tools.modal_runner.dev_plan import verified_digest

ROOT = run.ROOT
EVIDENCE = ROOT / "docs/evidence"
BOOTSTRAP = {"draws": 2000, "seed": 42}
POLICIES = ("small", "fallback", "gate", "matched_random", "repair", "hybrid", "oracle")
COMPARISONS = ("gate-matched_random", "gate-fallback", "hybrid-gate")
ARMS = (
    ("A.BFCL.original", "amendment6/eval/A", "bfcl-rows.json", "original", "A-calls.zip"),
    ("A.BFCL.structured", "amendment6/eval/A", "bfcl-rows.json", "structured", "A-calls.zip"),
    ("N1.A.BFCL.stripped", "n1/eval", "transient-rows.json", "stripped", "n1-eval-calls.zip"),
    ("B.BFCL.original", "amendment6/eval/B", "bfcl-rows.json", "original", "B-calls.zip"),
)


def load_rows(folder, rows_name):
    path = EVIDENCE / folder / rows_name
    verified_digest(path)
    return run.read(path)


def exposed(rows, arm):
    return [r for r in rows if r["arm"] == arm and r["exposed"] and r["fault"] != TERMINAL]


def referred(row):
    return row["route"] in ("optional", "mandatory")


def repeats_initial(row):
    """The fallback re-issued the failed first call unchanged: the first call was itself wrong."""
    actions = row["policies"]["fallback"].get("actions") or []
    return bool(actions) and short(actions[0]) == short(row["effective_initial"])


def anatomy(rows):
    """Counts that explain the gate's gain over keeping the small retry."""
    ok = {
        name: [bool(r["policies"][name]["success"]) for r in rows] for name in ("small", "fallback")
    }
    sent = [referred(r) for r in rows]
    mandatory = [r["route"] == "mandatory" for r in rows]
    small, big = ok["small"], ok["fallback"]
    count = lambda flags: sum(flags)  # noqa: E731
    return {
        "exposed": len(rows),
        "small_failures": count(not s for s in small),
        "rescuable": count(not s and b for s, b in zip(small, big, strict=True)),
        "fallback_breaks_small_success": count(
            s and not b for s, b in zip(small, big, strict=True)
        ),
        "referred": count(sent),
        "referred_mandatory": count(mandatory),
        "referred_small_failed": count(r and not s for r, s in zip(sent, small, strict=True)),
        "rescued": count(r and not s and b for r, s, b in zip(sent, small, big, strict=True)),
        "referred_in_vain": count(
            r and not s and not b for r, s, b in zip(sent, small, big, strict=True)
        ),
        "referral_broke_success": count(
            r and s and not b for r, s, b in zip(sent, small, big, strict=True)
        ),
        "missed_rescuable": count(
            not r and not s and b for r, s, b in zip(sent, small, big, strict=True)
        ),
        "both_fail_fallback_repeats_initial": count(
            not s and not b and repeats_initial(row)
            for row, s, b in zip(rows, small, big, strict=True)
        ),
    }


def rates(rows):
    return {
        name: sum(float(r["policies"][name]["success"]) for r in rows) / len(rows)
        for name in POLICIES
    }


def breakdown(rows, arm):
    episodes = exposed(rows, arm)
    per_fault = {}
    for fault in RECOVERABLE:
        subset = [r for r in episodes if r["fault"] == fault]
        per_fault[fault] = {"rates": rates(subset), "anatomy": anatomy(subset)}
    macro = {
        name: sum(per_fault[f]["rates"][name] for f in RECOVERABLE) / len(RECOVERABLE)
        for name in POLICIES
    }
    totals = {
        key: sum(per_fault[f]["anatomy"][key] for f in RECOVERABLE)
        for key in per_fault[RECOVERABLE[0]]["anatomy"]
    }
    intervals = development_intervals(rows, BOOTSTRAP, (arm,))
    return {
        "per_fault": per_fault,
        "fault_macro_rates": macro,
        "anatomy_total": totals,
        "intervals": {c: intervals[f"{arm}:{c}"] for c in COMPARISONS},
    }


def check_registered(result, folder, arm):
    """The recomputed intervals must equal the committed held-out summary where it has them."""
    path = EVIDENCE / folder / "bfcl-summary.json"
    verified_digest(path)
    saved = run.read(path)["paired_primary_intervals"]
    for comparison in COMPARISONS:
        registered = saved.get(f"{arm}:{comparison}") or {}
        if registered and registered != result["intervals"][comparison]:
            raise ValueError(
                f"{folder} {arm} {comparison}: recomputed intervals differ from the summary"
            )


def short(action):
    return None if action is None else {"tool_name": action["tool_name"], "args": action["args"]}


def example(row, calls, setting, kind):
    saved = json.loads(
        calls.read(
            f"calls/{setting}/small/{row['case_id']}/{row['fault']}/{row['arm']}/standard.json"
        )
    )
    p = row["policies"]
    return {
        "kind": kind,
        "case_id": row["case_id"],
        "fault": row["fault"],
        "route": row["route"],
        "error": row["error"],
        "initial_call": row["effective_initial"],
        "small_retry_nll": saved["response"]["nll"],
        "small": {
            "success": p["small"]["success"],
            "actions": [short(a) for a in p["small"]["actions"]],
        },
        "fallback": {
            "success": p["fallback"]["success"],
            "actions": [short(a) for a in p["fallback"]["actions"]],
        },
        "repair": {
            "success": p["repair"]["success"],
            "actions": [short(a) for a in p["repair"]["actions"]],
        },
        "gate_success": p["gate"]["success"],
        "hybrid_success": p["hybrid"]["success"],
    }


KINDS = (
    (
        "rescued",
        lambda r, p: referred(r) and not p["small"]["success"] and p["fallback"]["success"],
    ),
    (
        "referred_in_vain",
        lambda r, p: referred(r) and not p["small"]["success"] and not p["fallback"]["success"],
    ),
    (
        "missed_rescuable",
        lambda r, p: not referred(r) and not p["small"]["success"] and p["fallback"]["success"],
    ),
    ("repair_only", lambda r, p: p["repair"]["success"] and not p["gate"]["success"]),
)


def examples(rows, arm, calls, setting):
    """One worked example per kind: the candidate with the shortest serialized error and actions,
    ties broken by case_id then fault. A fixed rule, so the choice is not cherry-picked."""
    episodes = exposed(rows, arm)
    out = []
    for kind, test in KINDS:
        candidates = [r for r in episodes if test(r, r["policies"])]
        if not candidates:
            continue

        def size(r):
            p = r["policies"]
            text = json.dumps(
                [r["error"], p["small"]["actions"], p["fallback"]["actions"]], sort_keys=True
            )
            return (len(text), r["case_id"], r["fault"])

        out.append(
            example(min(candidates, key=size), calls, setting, kind)
            | {"candidates": len(candidates)}
        )
    return out


def analyse():
    result = {
        "status": "exploratory (not preregistered; run after held-out results were seen)",
        "faults": list(RECOVERABLE),
        "arms": {},
    }
    for name, folder, rows_name, arm, _ in ARMS:
        rows = load_rows(folder, rows_name)
        arm_result = breakdown(rows, arm)
        check_registered(arm_result, folder, arm)
        result["arms"][name] = arm_result
    name, folder, rows_name, arm, archive = ARMS[0]
    verified_digest(EVIDENCE / folder / archive)
    with zipfile.ZipFile(EVIDENCE / folder / archive) as calls:
        result["examples"] = {name: examples(load_rows(folder, rows_name), arm, calls, "transient")}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=EVIDENCE / "exploratory/fault_breakdown.json"
    )
    args = parser.parse_args()
    result = analyse()
    run.write_evidence(args.output, result)
    for name, arm in result["arms"].items():
        print(name)
        for fault in RECOVERABLE:
            a = arm["per_fault"][fault]["anatomy"]
            d = arm["intervals"]["gate-matched_random"][fault]
            print(
                f"  {fault:18s} small fail {a['small_failures']:3d}  "
                f"rescuable {a['rescuable']:3d}  referred {a['referred']:3d}  "
                f"rescued {a['rescued']:3d}  in vain {a['referred_in_vain']:3d}  "
                f"missed {a['missed_rescuable']:3d}  gate-rand {100 * d['difference']:+.2f} "
                f"[{100 * d['interval'][0]:+.2f}, {100 * d['interval'][1]:+.2f}]"
            )


if __name__ == "__main__":
    main()
