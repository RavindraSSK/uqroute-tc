"""ToolMisuseBench matched random grouped by fault only (CPU, exploratory).

Not preregistered; written after a mock review. The registered ToolMisuseBench protocol groups
matched random by domain x fault (its own task strata). BFCL groups by fault only. This script
recomputes ToolMisuseBench's expected matched-random successes with BFCL's grouping, from the
committed records, next to the registered grouping and the gate. Mandatory referrals are always
referred; tasks the gate marks not eligible keep the small retry, as in the registered summary.
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from tools.bfcl_recovery_v1 import run
from tools.modal_runner.dev_plan import verified_digest

ROOT = run.ROOT
SOURCES = {
    "A": ROOT / "docs/evidence/amendment6/eval/A/toolmisusebench-records.json",
    "C": ROOT / "docs/evidence/amendment7/eval/C/toolmisusebench-records.json",
}
OUTPUT = ROOT / "docs/evidence/exploratory/tmb_fault_only.json"
REFER = "plan_fault_conditioned_fallback"
NOT_ELIGIBLE = "not_eligible"


def episodes(path):
    verified_digest(path)
    records = run.read(path)
    fallback = {r["task_id"]: r["outcome"]["success"] for r in records["fallback"]}
    out = []
    for r in records["small"]:
        small = bool(r["small"]["success"])
        out.append({
            "stratum": tuple(r["stratum"]), "gate": r["gate"], "mandatory": bool(r["mandatory"]),
            "small": small, "fallback": bool(fallback.get(r["task_id"], small)),
        })
    return out


def matched_random(rows, key):
    total = sum(r["small"] for r in rows if r["gate"] == NOT_ELIGIBLE)
    groups = defaultdict(list)
    for r in rows:
        if r["gate"] != NOT_ELIGIBLE:
            groups[key(r["stratum"])].append(r)
    for group in groups.values():
        optional = [r for r in group if not r["mandatory"]]
        share = sum(r["gate"] == REFER for r in optional) / len(optional) if optional else 0.0
        for r in group:
            p = 1.0 if r["mandatory"] else share
            total += p * r["fallback"] + (1 - p) * r["small"]
    return total


def analyse():
    result = {}
    for pair, path in SOURCES.items():
        if not path.is_file():
            continue
        rows = episodes(path)
        n = len(rows)
        gate = sum(r["fallback"] if r["gate"] == REFER else r["small"] for r in rows)
        rescuable = [r for r in rows if not r["small"] and r["fallback"]]
        result[pair] = {
            "tasks": n,
            "gate_success": gate / n,
            "matched_random_domain_x_fault_registered": matched_random(rows, lambda s: s) / n,
            "matched_random_fault_only": matched_random(rows, lambda s: s[1]) / n,
            "rescuable": len(rescuable),
            "rescuable_strata": sorted({"/".join(r["stratum"]) for r in rescuable}),
            "rescuable_referred_by_gate": sum(r["gate"] == REFER for r in rescuable),
        }
    return {"status": "exploratory (not preregistered; written after a mock review)",
            "pairs": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    result = analyse()
    run.write_evidence(args.output, result)
    print(json.dumps(result["pairs"], indent=1))


if __name__ == "__main__":
    main()
