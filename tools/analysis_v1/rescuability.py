"""Exploratory rescuability analysis (CPU): can we tell, without the large model, when referral helps?

Not preregistered; written after the held-out and Amendment 7 results were known. Reported as
exploratory. A referral helps only when the small retry fails and the fallback succeeds. The
features are known before any fallback call: the fault type (from the error code), whether the
small retry repeats the failed first call unchanged, and the gate's own routing.

Policies compared on the primary arm, for the 32B fallback (Pair A) and the 72B fallback (Pair C):
  gate          the registered NLL gate
  cell rule     refer only where the gate refers and, on the training folds, referral helped on
                average in the same (fault, repeats-first-call) cell; mandatory referrals stay.
                Learned by 5-fold cross-validation over case groups (fold = rank of SHA-256 of
                '42:' + group, modulo 5), so no episode's own outcome decides its route
  repeat rule   refer only where the gate refers and the retry does not repeat the first call
                (no learning; stated as a hypothesis for future preregistered work)
Fault-macro success and referral rate; 2,000 paired group-bootstrap draws (seed 42) over the
registered group list.
"""

import argparse
import hashlib
from collections import defaultdict
from pathlib import Path

from tools.analysis_v1.cost_analysis import bootstrap, macro
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import TERMINAL, canonical
from tools.modal_runner.dev_plan import verified_digest

ROOT = run.ROOT
RUNS = {
    "A": ROOT / "docs/evidence/amendment6/eval/A/bfcl-rows.json",
    "C": ROOT / "docs/evidence/amendment7/eval/C/bfcl-rows.json",
}
FOLDS = 5


def call(action):
    return None if action is None else (action["tool_name"], canonical(action["args"]))


def episodes(rows, arm="original"):
    out = []
    for r in rows:
        if r["arm"] != arm or not r["exposed"] or r["fault"] == TERMINAL:
            continue
        p = r["policies"]
        actions = p["small"]["actions"]
        out.append(
            {
                "group": r["group"],
                "fault": r["fault"],
                "route": r["route"],
                "repeats": bool(actions) and call(actions[0]) == call(r["effective_initial"]),
                "small": float(p["small"]["success"]),
                "fallback": float(p["fallback"]["success"]),
                "matched_random": float(p["matched_random"]["success"]),
            }
        )
    return out


def fold(group):
    return int(hashlib.sha256(f"42:{group}".encode()).hexdigest(), 16) % FOLDS


def cell(e):
    return e["fault"], e["repeats"]


def cell_rule(records):
    """Cross-validated: refer a gate-referred episode only if its cell helped on the other folds."""
    routes = []
    for e in records:
        benefit = defaultdict(list)
        for t in records:
            if fold(t["group"]) != fold(e["group"]) and t["route"] == "optional":
                benefit[cell(t)].append(t["fallback"] - t["small"])
        helped = sum(benefit[cell(e)]) > 0 if benefit[cell(e)] else False
        routes.append(e["route"] == "mandatory" or (e["route"] == "optional" and helped))
    return routes


def with_policies(records):
    learned = cell_rule(records)
    for e, refer in zip(records, learned, strict=True):
        policies = {
            "gate": e["route"] != "small",
            "cell_rule": refer,
            "repeat_rule": e["route"] == "mandatory"
            or (e["route"] == "optional" and not e["repeats"]),
        }
        e["refer"] = {name: float(v) for name, v in policies.items()}
        e["success"] = {name: e["fallback"] if v else e["small"] for name, v in policies.items()}
    return records


def metrics(records):
    m = {
        "small": macro(records, lambda r: r["small"]),
        "fallback": macro(records, lambda r: r["fallback"]),
        "matched_random": macro(records, lambda r: r["matched_random"]),
        "rescuable": macro(records, lambda r: float(not r["small"] and r["fallback"])),
    }
    for name in ("gate", "cell_rule", "repeat_rule"):
        m[f"{name}.success"] = macro(records, lambda r, n=name: r["success"][n])
        m[f"{name}.referral"] = macro(records, lambda r, n=name: r["refer"][n])
    for name in ("cell_rule", "repeat_rule"):
        m[f"{name}_minus_gate.success"] = m[f"{name}.success"] - m["gate.success"]
        m[f"{name}_minus_gate.referral"] = m[f"{name}.referral"] - m["gate.referral"]
    return m


def table(records):
    """Gate-referred episodes by cell: how often referral rescued, broke or changed nothing."""
    out = defaultdict(lambda: {"referred": 0, "rescued": 0, "broke": 0})
    for e in records:
        if e["route"] == "optional":
            key = f"{e['fault']}|{'repeats' if e['repeats'] else 'changes'}"
            out[key]["referred"] += 1
            out[key]["rescued"] += int(not e["small"] and e["fallback"])
            out[key]["broke"] += int(e["small"] and not e["fallback"])
    return dict(sorted(out.items()))


def analyse():
    result = {
        "status": "exploratory (not preregistered; written after held-out and Amendment 7 results)",
        "folds": FOLDS,
        "pairs": {},
    }
    for pair, path in RUNS.items():
        verified_digest(path)
        rows = run.read(path)
        records = with_policies(episodes(rows))
        result["pairs"][pair] = {
            "episodes": len(records),
            "cells": table(records),
            "metrics": bootstrap(records, metrics, {r["group"] for r in rows}),
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "docs/evidence/exploratory/rescuability.json"
    )
    args = parser.parse_args()
    result = analyse()
    run.write_evidence(args.output, result)
    for pair, value in result["pairs"].items():
        print(pair, value["episodes"])
        for k, s in value["metrics"].items():
            print(
                f"  {k:32s} {100 * s['estimate']:+7.2f} [{100 * s['ci95'][0]:+.2f}, {100 * s['ci95'][1]:+.2f}]"
            )
        for k, v in value["cells"].items():
            print("   ", k, v)


if __name__ == "__main__":
    main()
