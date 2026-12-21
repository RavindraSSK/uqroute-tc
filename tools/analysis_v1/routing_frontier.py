"""Exploratory: three checks on the primary arm asked for by the round-1 internal review (CPU).

Not preregistered; written after the held-out results were known, from committed evidence only.

1. Ungrouped matched random: random referral at the gate's overall referral rate, without
   matching the rate within each fault type, compared with the gate (fault-macro success, as the
   registered estimand). Shows how much of the gate's comparison depends on the per-fault matching.
2. Referral frontier: fault-macro success at every referral budget for an oracle (refers rescues
   first, then neutral episodes, then harms), for referral ranked by mean retry NLL, and for random
   referral (expected value). The gate's registered operating point is marked.
3. AUROC of mean retry NLL for the failures that matter: rescuable failures (small retry fails,
   fallback succeeds) against passed retries, and rescuable against unrescuable failures.

2,000 bootstrap draws, seed 42, resampling whole case groups with shared draws.
"""

import argparse
import json
import math
import zipfile
from collections import defaultdict
from random import Random

from tools.analysis_v1.signal_comparison import DRAWS, EVIDENCE, SEED, percentile
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import TERMINAL
from tools.modal_runner.dev_plan import verified_digest

ROOT = run.ROOT
OUT = EVIDENCE / "exploratory/routing_frontier.json"
FOLDER, ARCHIVE, ROWS, ARM = "amendment6/eval/A", "A-calls.zip", "bfcl-rows.json", "original"
GRID = [i / 20 for i in range(21)]


def records():
    path = EVIDENCE / FOLDER
    for name in (ROWS, ARCHIVE, "manifest.json"):
        verified_digest(path / name)
    setting = run.read(path / "manifest.json")["bfcl_setting"]
    calls = zipfile.ZipFile(path / ARCHIVE)
    out = []
    for row in run.read(path / ROWS):
        if row["arm"] != ARM or row["fault"] == TERMINAL or not row["exposed"]:
            continue
        name = f"calls/{setting}/small/{row['case_id']}/{row['fault']}/{ARM}/standard.json"
        response = json.loads(calls.read(name))["response"]
        nll = response["nll"]
        if response["action"] is None or type(nll) not in (int, float) or not math.isfinite(nll):
            nll = None
        p = row["policies"]
        out.append(
            {
                "group": row["group"],
                "fault": row["fault"],
                "nll": nll,
                "small": float(p["small"]["success"]),
                "fallback": float(p["fallback"]["success"]),
                "gate": float(p["gate"]["success"]),
                "referred": row["route"]
                == "optional",  # the gate referred the retry to the fallback
                "matched_random": float(p["matched_random"]["success"]),
            }
        )
    return out


def macro(rows, value):
    """Mean of value(row) within each fault, then over faults (the registered fault-macro rate)."""
    by_fault = defaultdict(list)
    for r in rows:
        by_fault[r["fault"]].append(value(r))
    return sum(sum(v) / len(v) for v in by_fault.values()) / len(by_fault)


def ungrouped(rows):
    rate = sum(r["referred"] for r in rows) / len(rows)
    random = macro(rows, lambda r: r["small"] + rate * (r["fallback"] - r["small"]))
    gate = macro(rows, lambda r: r["gate"])
    grouped = macro(rows, lambda r: r["matched_random"])
    return {
        "gate": gate,
        "ungrouped_random": random,
        "grouped_random": grouped,
        "referral_rate": rate,
        "gate_minus_ungrouped": gate - random,
        "gate_minus_grouped": gate - grouped,
    }


def at_budget(rows, order, k):
    referred = set(order[:k])
    return macro(rows, lambda r: r["fallback"] if id(r) in referred else r["small"])


def off_argmax():
    """Retries whose decoded tokens leave the raw (pre-penalty) argmax at least once.

    vLLM returns raw log-probs, so only these retries can have been changed by the
    repetition penalty (or by sampling at temperature 0.01)."""
    path = EVIDENCE / FOLDER
    setting = run.read(path / "manifest.json")["bfcl_setting"]
    calls = zipfile.ZipFile(path / ARCHIVE)
    out = {}
    for role in ("small", "fallback"):
        total, changed, changed_failed = 0, 0, 0
        for row in run.read(path / ROWS):
            if row["arm"] != ARM or row["fault"] == TERMINAL or not row["exposed"]:
                continue
            name = f"calls/{setting}/{role}/{row['case_id']}/{row['fault']}/{ARM}/standard.json"
            tokens = json.loads(calls.read(name))["response"]["choice"]["logprobs"]["content"]
            total += 1
            if any(
                max(t["logprob"] for t in tok["top_logprobs"]) > tok["logprob"] + 1e-9
                for tok in tokens
            ):
                changed += 1
                changed_failed += not row["policies"][role]["success"]
        out[role] = {"retries": total, "off_argmax": changed, "off_argmax_failed": changed_failed}
    return out


def replan_split():
    """Amendment 11: gate minus matched random (fault-macro), split into rescue
    (small fails, fallback succeeds) and harm avoidance (small succeeds, fallback fails)."""
    path = EVIDENCE / "amendment11" / "eval" / "transient-rows.json"
    verified_digest(path)
    by_fault = defaultdict(list)
    for r in run.read(path):
        if r["exposed"]:
            by_fault[r["fault"]].append(r)
    parts = {"rescue": 0.0, "harm_avoidance": 0.0}
    for fault_rows in by_fault.values():
        rate = sum(r["route"] == "optional" for r in fault_rows) / len(fault_rows)
        for r in fault_rows:
            d = r["policies"]["fallback"]["success"] - r["policies"]["small"]["success"]
            if d:
                share = ((r["route"] == "optional") - rate) * d / len(fault_rows) / len(by_fault)
                parts["rescue" if d > 0 else "harm_avoidance"] += share
    parts["total"] = parts["rescue"] + parts["harm_avoidance"]
    return parts


def rescue_targeting(rows):
    """Rescuable failures the gate refers, against the expected number under matched random
    (each fault's referral rate applied to that fault's rescuable failures)."""
    by_fault = defaultdict(list)
    for r in rows:
        by_fault[r["fault"]].append(r)
    gate = expected = total = 0
    for fault_rows in by_fault.values():
        rate = sum(r["referred"] for r in fault_rows) / len(fault_rows)
        rescuable = [r for r in fault_rows if r["small"] == 0 and r["fallback"] == 1]
        gate += sum(r["referred"] for r in rescuable)
        expected += rate * len(rescuable)
        total += len(rescuable)
    return {"rescuable": total, "gate_referred": gate, "matched_random_expected": expected}


def frontier(rows):
    n = len(rows)
    # oracle: rescues first, then neutral, then harms; NLL: highest first, unscored retries first
    oracle = [id(r) for r in sorted(rows, key=lambda r: -(r["fallback"] - r["small"]))]
    by_nll = [
        id(r) for r in sorted(rows, key=lambda r: -(math.inf if r["nll"] is None else r["nll"]))
    ]
    curve = []
    for f in GRID:
        k = round(f * n)
        curve.append(
            {
                "referral": f,
                "oracle": at_budget(rows, oracle, k),
                "nll_rank": at_budget(rows, by_nll, k),
                "random": macro(rows, lambda r, f=f: r["small"] + f * (r["fallback"] - r["small"])),
            }
        )
    return curve


def auroc(positives, negatives):
    pairs = len(positives) * len(negatives)
    if not pairs:
        return None
    return sum((p > q) + 0.5 * (p == q) for p in positives for q in negatives) / pairs


def detection(rows):
    scored = [r for r in rows if r["nll"] is not None]
    rescuable = [r["nll"] for r in scored if r["small"] == 0 and r["fallback"] == 1]
    unrescuable = [r["nll"] for r in scored if r["small"] == 0 and r["fallback"] == 0]
    passed = [r["nll"] for r in scored if r["small"] == 1]
    failed = rescuable + unrescuable
    # within-fault (stratified) AUROC: only rescuable/unrescuable pairs from the same fault,
    # the comparison matched random makes
    num = den = 0
    for fault in sorted({r["fault"] for r in scored}):
        res = [
            r["nll"]
            for r in scored
            if r["fault"] == fault and r["small"] == 0 and r["fallback"] == 1
        ]
        unr = [
            r["nll"]
            for r in scored
            if r["fault"] == fault and r["small"] == 0 and r["fallback"] == 0
        ]
        num += sum((a > b) + 0.5 * (a == b) for a in res for b in unr)
        den += len(res) * len(unr)
    return {
        "rescuable_vs_unrescuable_within_fault": num / den if den else None,
        "failed_vs_passed": auroc(failed, passed),
        "rescuable_vs_passed": auroc(rescuable, passed),
        "rescuable_vs_unrescuable": auroc(rescuable, unrescuable),
        "counts": {
            "rescuable": len(rescuable),
            "unrescuable": len(unrescuable),
            "passed": len(passed),
        },
    }


def interval(values):
    values = sorted(v for v in values if v is not None)
    return [percentile(values, 0.025), percentile(values, 0.975)]


def analyse():
    rows = records()
    by_group = defaultdict(list)
    for r in rows:
        by_group[r["group"]].append(r)
    groups = sorted(by_group)
    point_u, point_d = ungrouped(rows), detection(rows)
    rng = Random(SEED)
    draws_u, draws_g, draws_r, draws_x, draws_w = [], [], [], [], []
    for _ in range(DRAWS):
        sample = [r for g in rng.choices(groups, k=len(groups)) for r in by_group[g]]
        u, d = ungrouped(sample), detection(sample)
        draws_u.append(u["gate_minus_ungrouped"])
        draws_g.append(u["gate_minus_grouped"])
        draws_r.append(d["rescuable_vs_passed"])
        draws_x.append(d["rescuable_vs_unrescuable"])
        draws_w.append(d["rescuable_vs_unrescuable_within_fault"])
    gate_rate = point_u["referral_rate"]
    return {
        "status": "exploratory (not preregistered; written after held-out results were known)",
        "arm": "A.BFCL.original",
        "bootstrap": {"draws": DRAWS, "seed": SEED, "unit": "case group"},
        "episodes": len(rows),
        "groups": len(groups),
        "ungrouped_random": point_u
        | {
            "gate_minus_ungrouped_ci95": interval(draws_u),
            "gate_minus_grouped_ci95": interval(draws_g),
        },
        "rescue_targeting": rescue_targeting(rows),
        "off_argmax": off_argmax(),
        "replan_split": replan_split(),
        "frontier": {
            "grid": frontier(rows),
            "gate_point": {"referral": gate_rate, "success": point_u["gate"]},
        },
        "detection": point_d
        | {
            "rescuable_vs_passed_ci95": interval(draws_r),
            "rescuable_vs_unrescuable_ci95": interval(draws_x),
            "rescuable_vs_unrescuable_within_fault_ci95": interval(draws_w),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check", action="store_true", help="recompute and compare with the committed file"
    )
    args = parser.parse_args()
    result = analyse()
    if args.check:
        same = json.loads(OUT.read_text(encoding="utf-8")) == json.loads(json.dumps(result))
        print("identical" if same else "DIFFERENT")
        raise SystemExit(0 if same else 1)
    run.write_evidence(OUT, result)
    u, d = result["ungrouped_random"], result["detection"]
    gain, ci = u["gate_minus_ungrouped"], u["gate_minus_ungrouped_ci95"]
    print(f"gate - ungrouped random {100 * gain:+.2f} {ci}")
    passed, other = d["rescuable_vs_passed"], d["rescuable_vs_unrescuable"]
    print(f"AUROC rescuable vs passed {passed:.2f}, vs unrescuable {other:.2f}")


if __name__ == "__main__":
    main()
