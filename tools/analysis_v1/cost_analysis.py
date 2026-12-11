"""Cost, latency and budget-curve analysis (CPU) per docs/research_track_v1/COST_ANALYSIS_PLAN_V1.md.

Secondary and descriptive. Uses only saved held-out evidence; sends no request.
- Recovery cost per policy: measured wall seconds of the recovery calls the policy uses
  (small retry, plus fallback where referred; matched random at its expected probability;
  hybrid at its recorded model calls). Initial requests are shared and reported separately.
- Fault-macro means, paired group bootstrap (2,000 draws, seed 42), ratios inside each draw.
- Dollars: A100-seconds × $3.39 per hour (the rate used for every budget decision).
- Budget curve: development-fitted cutoffs at 5–50% referral applied offline to the saved
  held-out responses (gate only; 25% is the registered point).
"""

import argparse
import json
import zipfile
from collections import defaultdict
from math import isfinite
from pathlib import Path
from random import Random

from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.experiment import fit_cutoff
from tools.bfcl_recovery_v1.simulator import RECOVERABLE, TERMINAL, advertised, load_panel
from tools.modal_runner.dev_plan import verified_digest

ROOT = run.ROOT
EVIDENCE = ROOT / "docs/evidence/amendment6"
DOLLARS_PER_SECOND = 3.39 / 3600
DRAWS, SEED = 2000, 42
POLICIES = ("small", "gate", "matched_random", "fallback", "hybrid", "repair")
FRACTIONS = (0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50)


def read_calls(path):
    archive = zipfile.ZipFile(path)
    return lambda key: json.loads(archive.read(f"calls/{key}.json"))


def episodes(rows, arm, calls, schemas, setting):
    """Per exposed recoverable episode: outcomes, routing inputs and measured recovery seconds."""
    out = []
    for row in rows:
        if row["arm"] != arm or row["fault"] == TERMINAL or not row["exposed"]:
            continue
        base = f"{setting}/{{role}}/{row['case_id']}/{row['fault']}/{arm}/{{policy}}"

        def call(role, policy="standard"):
            return calls(base.format(role=role, policy=policy))["response"]

        small, fallback = call("small"), call("fallback")
        policies = row["policies"]
        hybrid_calls = policies["hybrid"].get("model_calls", {"small_retry": 0, "fallback": 0})
        hybrid_seconds = 0.0
        if hybrid_calls.get("small_retry"):
            hybrid_seconds += call("small", "hybrid")["seconds"]
        if hybrid_calls.get("fallback"):
            hybrid_seconds += call("fallback", "hybrid")["seconds"]
        scored = (small["action"] is not None and advertised(schemas[row["case_id"]], small["action"])
                  and type(small["nll"]) in (int, float) and isfinite(small["nll"]))
        p = policies["matched_random"]["fallback_probability"]
        referred = row["route"] != "small"
        out.append({
            "group": row["group"], "fault": row["fault"], "route": row["route"],
            "nll": small["nll"] if scored else None,
            "success": {name: float(policies[name]["success"]) for name in POLICIES},
            "small_ok": float(policies["small"]["success"]), "fallback_ok": float(policies["fallback"]["success"]),
            "seconds": {
                "small": small["seconds"], "fallback": fallback["seconds"],
                "gate": small["seconds"] + (fallback["seconds"] if referred else 0.0),
                "matched_random": small["seconds"] + p * fallback["seconds"],
                "hybrid": hybrid_seconds, "repair": 0.0,
            },
            "fallback_calls": {"small": 0.0, "fallback": 1.0, "gate": float(referred), "matched_random": p,
                               "hybrid": float(hybrid_calls.get("fallback", 0)), "repair": 0.0},
            "tokens": {
                "small": small["usage"]["total_tokens"], "fallback": fallback["usage"]["total_tokens"],
                "gate": small["usage"]["total_tokens"] + (fallback["usage"]["total_tokens"] if referred else 0),
                "matched_random": small["usage"]["total_tokens"] + p * fallback["usage"]["total_tokens"],
            },
        })
    return out


def macro(records, value):
    per_fault = defaultdict(list)
    for record in records:
        per_fault[record["fault"]].append(value(record))
    if set(per_fault) != set(RECOVERABLE):
        return None
    return sum(sum(v) / len(v) for v in per_fault.values()) / len(RECOVERABLE)


def metrics(records):
    m = {}
    for name in POLICIES:
        m[f"{name}.success"] = macro(records, lambda r, n=name: r["success"][n])
        m[f"{name}.seconds"] = macro(records, lambda r, n=name: r["seconds"][n])
        m[f"{name}.fallback_rate"] = macro(records, lambda r, n=name: r["fallback_calls"][n])
    small, gate, fallback = (m[f"{n}.success"] for n in ("small", "gate", "fallback"))
    m["relative_cost.gate_vs_fallback"] = (m["gate.seconds"] / m["fallback.seconds"]
                                           if m["fallback.seconds"] else None)
    m["gain.fallback_minus_small"] = fallback - small
    m["gain_retention.gate"] = (gate - small) / (fallback - small) if fallback - small else None
    for name in ("gate", "fallback"):
        delta = m[f"{name}.success"] - small
        m[f"cost_per_extra_success.{name}"] = (
            (m[f"{name}.seconds"] - m["small.seconds"]) / delta if delta > 0 else None)
    return m


def percentile(values, p):
    ordered = sorted(values)
    return ordered[round((len(ordered) - 1) * p)]


def bootstrap(records, function, groups=None):
    # Resample the same group list as the registered intervals (all rows of the arm, exposed or not).
    groups = sorted(groups if groups is not None else {r["group"] for r in records})
    by_group = defaultdict(list)
    for record in records:
        by_group[record["group"]].append(record)
    point = function(records)
    rng = Random(SEED)
    draws = [function([r for g in rng.choices(groups, k=len(groups)) for r in by_group[g]]) for _ in range(DRAWS)]
    out = {}
    for key, estimate in point.items():
        values = [d[key] for d in draws if d.get(key) is not None]
        out[key] = {"estimate": estimate,
                    "ci95": [percentile(values, .025), percentile(values, .975)] if values else None}
    return out


def gate_at_cutoff(records, cutoff):
    """Gate and matched random for a cutoff, replicating gate_route and matched_random."""
    routed = []
    strata = defaultdict(list)
    for r in records:
        route = "mandatory" if r["nll"] is None else ("optional" if r["nll"] > cutoff else "small")
        routed.append((r, route))
        strata[r["fault"]].append(route)
    probability = {f: (sum(x == "optional" for x in rs) / max(1, sum(x != "mandatory" for x in rs)))
                   for f, rs in strata.items()}
    out = []
    for r, route in routed:
        p = 1.0 if route == "mandatory" else probability[r["fault"]]
        gate_ok = r["small_ok"] if route == "small" else r["fallback_ok"]
        out.append(r | {"curve_gate": gate_ok, "curve_random": (1 - p) * r["small_ok"] + p * r["fallback_ok"],
                        "curve_referred": float(route != "small"),
                        "curve_seconds": r["seconds"]["small"] + (r["seconds"]["fallback"] if route != "small" else 0)})
    return out


def budget_curve(records, dev_inputs, groups=None):
    curve = []
    for fraction in FRACTIONS:
        fitted = fit_cutoff(dev_inputs, fraction)
        if fitted["cutoff"] is None:
            continue
        scored = gate_at_cutoff(records, fitted["cutoff"])

        def point(sample):
            return {"gate.success": macro(sample, lambda r: r["curve_gate"]),
                    "matched_random.success": macro(sample, lambda r: r["curve_random"]),
                    "gate_minus_random": macro(sample, lambda r: r["curve_gate"] - r["curve_random"]),
                    "fallback_rate": macro(sample, lambda r: r["curve_referred"]),
                    "recovery_seconds": macro(sample, lambda r: r["curve_seconds"])}

        curve.append({"fraction": fraction, "dev_cutoff": fitted["cutoff"], "registered": fraction == 0.25,
                      **bootstrap(scored, point, groups)})
    return curve


def check_registered(records, rows_summary, arm):
    """At the registered cutoff the recomputed gate must equal the saved scorer's gate."""
    saved = rows_summary["fault_macro_rates"][arm]
    recomputed = macro(records, lambda r: r["success"]["gate"])
    if abs(recomputed - saved["gate"]["primary_successes"]) > 1e-12:
        raise ValueError(f"Recomputed gate success differs from the saved summary for {arm}.")


def analyse(wheel):
    _, cases = load_panel(ROOT / "config/bfcl_multiturn_panel_v1.json", wheel, run.PANEL_SHA, "evaluation")
    schemas = {case.case_id: case.schemas for case in cases}
    result = {"plan": "docs/research_track_v1/COST_ANALYSIS_PLAN_V1.md", "dollars_per_a100_hour": 3.39,
              "bfcl": {}, "toolmisusebench": None}
    for pair, arms in (("A", ("original", "structured")), ("B", ("original",))):
        folder = EVIDENCE / "eval" / pair
        for name in ("bfcl-rows.json", "bfcl-summary.json", f"{pair}-calls.zip"):
            verified_digest(folder / name)
        rows, summary = run.read(folder / "bfcl-rows.json"), run.read(folder / "bfcl-summary.json")
        setting = run.read(folder / "manifest.json")["bfcl_setting"]
        calls = read_calls(folder / f"{pair}-calls.zip")
        initial_seconds = [calls(f"initial/{c}")["response"]["seconds"] for c in run.read(folder / "manifest.json")["case_ids"]]
        for arm in arms:
            records = episodes(rows, arm, calls, schemas, setting)
            groups = {row["group"] for row in rows}
            check_registered(records, summary, arm)
            arm_name = f"{pair}.BFCL.{arm}"
            dev_record = run.read(EVIDENCE / "dev" / pair / "arms" / f"{arm_name}.json")
            stats = bootstrap(records, metrics, groups)
            dollars = {f"{n}.dollars_per_episode": {k: (None if v is None else (v * DOLLARS_PER_SECOND if not isinstance(v, list) else [x * DOLLARS_PER_SECOND for x in v]))
                                                    for k, v in stats[f"{n}.seconds"].items()} for n in POLICIES}
            result["bfcl"][arm_name] = {
                "setting": setting, "exposed_episodes": len(records),
                "shared_initial_seconds_mean": sum(initial_seconds) / len(initial_seconds),
                "metrics": stats | dollars,
                "budget_curve": budget_curve(records, dev_record["cutoff_inputs"]["gate"], groups),
            }
    tmb = EVIDENCE / "eval/A/toolmisusebench-summary.json"
    verified_digest(tmb)
    result["toolmisusebench"] = {
        policy: {k: v for k, v in values.items()}
        for policy, values in run.read(tmb)["policies"].items()
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, default=ROOT / "inputs/amendment6/bfcl_eval-2026.3.23-py3-none-any.whl")
    parser.add_argument("--output", type=Path, default=ROOT / "docs/evidence/cost/cost_analysis.json")
    args = parser.parse_args()
    result = analyse(args.wheel)
    run.write_evidence(args.output, result)
    print(json.dumps({arm: {k: v["estimate"] for k, v in value["metrics"].items()
                            if any(s in k for s in ("success", "seconds", "fallback_rate", "relative", "retention", "per_extra"))}
                      for arm, value in result["bfcl"].items()}, indent=1))


if __name__ == "__main__":
    main()
