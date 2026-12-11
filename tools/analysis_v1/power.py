"""Minimum detectable effect (CPU): how large a gate gain could this panel reliably detect?

Not preregistered; written after every result was known. Reported as exploratory. It answers a
reviewer's "is it underpowered?" with numbers, from the registered resampling itself.

For each registered paired contrast on the 78-case BFCL evaluation panel (gate - matched random,
hybrid - gate), per arm:
  draws        the registered paired group bootstrap (development_intervals: 2,000 draws of the
               registered group list, seed 42, fault-macro), rebuilt draw by draw; its 2.5% and
               97.5% percentiles must equal the committed interval exactly
  se           standard deviation of those draws
  mde          (z_{1-alpha/2} + z_{power}) * se: the true difference that a two-sided test at
               alpha = 0.05 would detect with 80% (and 90%) power, normal approximation
  groups_for_observed
               case groups the same design would need for 80% power at the observed difference,
               assuming se shrinks as 1/sqrt(groups): groups * (mde80 / observed)^2
The original Qwen2.5-7B -> 14B study has no committed per-episode rows, so its se is approximated
from the committed interval as width / (2 * 1.96) and marked as such.
"""

import argparse
import statistics
from collections import defaultdict
from pathlib import Path
from random import Random

from tools.analysis_v1.cross_study import ORIGINAL, ORIGINAL_SHA256, pinned
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import RECOVERABLE, TERMINAL
from tools.modal_runner.dev_plan import verified_digest

ROOT = run.ROOT
EVIDENCE = ROOT / "docs/evidence"
BOOTSTRAP = {"draws": 2000, "seed": 42}
Z_ALPHA = 1.959963984540054  # two-sided alpha = 0.05
Z_POWER = {"80": 0.8416212335729143, "90": 1.2815515655446004}
CONTRASTS = (("gate", "matched_random"), ("hybrid", "gate"))
RUNS = (
    ("A", "amendment6/eval/A", ("original", "structured")),
    ("B", "amendment6/eval/B", ("original",)),
    ("C", "amendment7/eval/C", ("original", "structured")),
)


def draws(rows, arm, treatment, comparison, config=BOOTSTRAP):
    """Point estimate and the registered bootstrap draws of a fault-macro paired difference.

    Mirrors experiment.development_intervals: the same group list, the same Random(seed) and the
    same draw order, so its percentiles reproduce the committed intervals exactly."""
    exposed = [r for r in rows if r["exposed"] and r["fault"] != TERMINAL and r["arm"] == arm]
    by_group = defaultdict(list)
    for r in exposed:
        delta = r["policies"][treatment]["success"] - r["policies"][comparison]["success"]
        by_group[r["group"]].append((r["fault"], delta))
    groups = sorted({r["group"] for r in rows})
    rng = Random(config["seed"])
    chosen = [rng.choices(groups, k=len(groups)) for _ in range(config["draws"])]

    def estimate(selected):
        strata = defaultdict(list)
        for g in selected:
            for fault, delta in by_group[g]:
                strata[fault].append(delta)
        if set(strata) != set(RECOVERABLE):
            return None
        return sum(sum(v) / len(v) for v in strata.values()) / len(RECOVERABLE)

    values = [v for v in (estimate(s) for s in chosen) if v is not None]
    return estimate(groups), values, len({r["group"] for r in exposed})


def percentile(ordered, p):
    return ordered[round((len(ordered) - 1) * p)]


def power_summary(observed, se, groups):
    out = {"se": se}
    for level, z in Z_POWER.items():
        out[f"mde{level}"] = (Z_ALPHA + z) * se
    out["groups_for_observed"] = groups * (out["mde80"] / observed) ** 2 if observed > 0 else None
    return out


def replication(folder, arms):
    rows_path = EVIDENCE / folder / "bfcl-rows.json"
    summary_path = EVIDENCE / folder / "bfcl-summary.json"
    verified_digest(rows_path)
    verified_digest(summary_path)
    rows = run.read(rows_path)
    registered = run.read(summary_path)["paired_primary_intervals"]
    out = {}
    for arm in arms:
        for treatment, comparison in CONTRASTS:
            key = f"{arm}:{treatment}-{comparison}"
            observed, values, groups = draws(rows, arm, treatment, comparison)
            ordered = sorted(values)
            interval = [percentile(ordered, 0.025), percentile(ordered, 0.975)]
            saved = registered[key]["overall"]
            if observed != saved["difference"] or interval != saved["interval"]:
                raise ValueError(
                    f"{folder} {key}: rebuilt draws do not reproduce the registered interval"
                )
            out[key] = {
                "observed": observed,
                "ci95": interval,
                "exposed_groups": groups,
                "draws": len(values),
            } | power_summary(observed, statistics.pstdev(values), groups)
    return out


def original_study():
    """Same 78 cases as the replications; their group map comes from Pair A's committed rows."""
    summary = pinned(ORIGINAL, ORIGINAL_SHA256)
    rows_path = EVIDENCE / "amendment6/eval/A/bfcl-rows.json"
    verified_digest(rows_path)
    group_of = {r["case_id"]: r["group"] for r in run.read(rows_path)}
    if set(summary["case_ids"]) != set(group_of):
        raise ValueError("the original study's cases are not the replication panel")
    groups = len({group_of[c] for c in summary["case_ids"]})
    out = {}
    for arm in ("original", "structured"):
        for treatment, comparison in CONTRASTS:
            key = f"{arm}:{treatment}-{comparison}"
            saved = summary["paired_primary_intervals"][key]["overall"]
            lo, hi = saved["interval"]
            out[key] = {
                "observed": saved["difference"],
                "ci95": saved["interval"],
                "exposed_groups": groups,
                "se_note": "approximated from the committed interval: width / (2 * 1.96)",
            } | power_summary(saved["difference"], (hi - lo) / (2 * Z_ALPHA), groups)
    return out


def analyse():
    result = {
        "status": "exploratory (not preregistered; written after every result was known)",
        "method": {
            "alpha": 0.05,
            "sides": 2,
            "power": [0.8, 0.9],
            "approximation": "normal, se from the registered paired group bootstrap",
            "bootstrap": BOOTSTRAP,
        },
        "studies": {"original": original_study()},
    }
    for pair, folder, arms in RUNS:
        result["studies"][pair] = replication(folder, arms)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=EVIDENCE / "exploratory/power.json")
    args = parser.parse_args()
    result = analyse()
    run.write_evidence(args.output, result)
    for study, contrasts in result["studies"].items():
        for key, v in contrasts.items():
            need = v["groups_for_observed"]
            print(
                f"{study:9s} {key:34s} obs {100 * v['observed']:+5.2f}  se {100 * v['se']:4.2f}  "
                f"MDE80 {100 * v['mde80']:4.2f}  MDE90 {100 * v['mde90']:4.2f}  "
                f"groups for obs @80%: {'-' if need is None else round(need)}"
            )


if __name__ == "__main__":
    main()
