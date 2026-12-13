"""Exploratory: AUROC of mean retry NLL within each fault, and stratified by fault (CPU).

Not preregistered; written after a mock review asked whether the pooled AUROC is inflated by
separating fault types, which matched random already matches. Same population and outcome as
signal_comparison (scored small retries; outcome: the small retry fails the primary endpoint).
The stratified AUROC counts only failed/passed pairs from the same fault. 2,000 bootstrap draws,
seed 42, resampling whole case groups with shared draws.
"""

import argparse
import json
import math
import zipfile
from collections import defaultdict
from pathlib import Path
from random import Random

from tools.analysis_v1.signal_comparison import BFCL_ARMS, DRAWS, EVIDENCE, SEED, percentile
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import TERMINAL, advertised, load_panel
from tools.modal_runner.dev_plan import verified_digest

ROOT = run.ROOT


def records(folder, archive, rows_name, arm, schemas):
    path = EVIDENCE / folder
    for name in (rows_name, archive):
        verified_digest(path / name)
    setting = ("transient" if rows_name.startswith("transient")
               else run.read(path / "manifest.json")["bfcl_setting"])
    calls = zipfile.ZipFile(path / archive)
    out = []
    for row in run.read(path / rows_name):
        if row["arm"] != arm or row["fault"] == TERMINAL or not row["exposed"]:
            continue
        name = f"calls/{setting}/small/{row['case_id']}/{row['fault']}/{arm}/standard.json"
        response = json.loads(calls.read(name))["response"]
        nll = response["nll"]
        action = response["action"]
        if (action is None or not advertised(schemas[row["case_id"]], action)
                or type(nll) not in (int, float) or not math.isfinite(nll)):
            continue
        out.append({"group": row["group"], "fault": row["fault"], "nll": nll,
                    "failed": not row["policies"]["small"]["success"]})
    return out


def pairs(sample):
    """(concordant + ties/2, pairs) over failed/passed pairs."""
    failed = [r["nll"] for r in sample if r["failed"]]
    passed = [r["nll"] for r in sample if not r["failed"]]
    return sum((f > p) + 0.5 * (f == p) for f in failed for p in passed), len(failed) * len(passed)


def point(sample, faults):
    out = {}
    num = den = 0
    for fault in faults:
        n, d = pairs([r for r in sample if r["fault"] == fault])
        out[fault] = n / d if d else None
        num, den = num + n, den + d
    n, d = pairs(sample)
    out["pooled"] = n / d if d else None
    out["stratified"] = num / den if den else None
    return out


def analyse_arm(rows):
    faults = sorted({r["fault"] for r in rows})
    by_group = defaultdict(list)
    for r in rows:
        by_group[r["group"]].append(r)
    groups = sorted(by_group)
    estimate = point(rows, faults)
    rng = Random(SEED)
    draws = []
    for _ in range(DRAWS):
        sample = [r for g in rng.choices(groups, k=len(groups)) for r in by_group[g]]
        draws.append(point(sample, faults))
    auroc = {}
    for key, value in estimate.items():
        values = [d[key] for d in draws if d[key] is not None]
        ci = [percentile(values, .025), percentile(values, .975)] if values else None
        auroc[key] = {"estimate": value, "ci95": ci}
    counts = {f: {"retries": sum(r["fault"] == f for r in rows),
                  "failures": sum(r["fault"] == f and r["failed"] for r in rows)} for f in faults}
    return {"counts": counts, "auroc": auroc}


def analyse(wheel):
    _, cases = load_panel(ROOT / "config/bfcl_multiturn_panel_v1.json", wheel, run.PANEL_SHA,
                          "evaluation")
    schemas = {case.case_id: case.schemas for case in cases}
    result = {"status": "exploratory (not preregistered; run after held-out results were seen)",
              "signal": "mean_nll", "arms": {}}
    for name, folder, archive, rows_name, arm in BFCL_ARMS:
        result["arms"][name] = analyse_arm(records(folder, archive, rows_name, arm, schemas))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path,
                        default=ROOT / "inputs/amendment6/bfcl_eval-2026.3.23-py3-none-any.whl")
    parser.add_argument("--output", type=Path,
                        default=EVIDENCE / "exploratory/within_fault_auroc.json")
    args = parser.parse_args()
    result = analyse(args.wheel)
    run.write_evidence(args.output, result)
    for arm, value in result["arms"].items():
        print(arm, value["counts"])
        for key, a in value["auroc"].items():
            if a["estimate"] is not None:
                print(f"   {key:22s} {a['estimate']:.2f} [{a['ci95'][0]:.2f}, {a['ci95'][1]:.2f}]")


if __name__ == "__main__":
    main()
