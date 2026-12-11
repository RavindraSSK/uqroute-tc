"""Token-price sensitivity (CPU) per docs/research_track_v1/COST_ANALYSIS_PLAN_V1.md.

Secondary and descriptive, like the A100-seconds analysis it accompanies. Uses only saved
held-out calls; sends no request. Each recovery call is priced as its saved prompt and
completion tokens times the fixed public price table in config/model_api_prices_v1.json
(one provider page, committed before this ran). Policies pay for the calls they use:
small retry, plus the fallback where referred; matched random at its expected referral
probability; hybrid at its recorded model calls; repair pays nothing. Initial requests are
shared by every policy and are excluded.
It also reports a price-free break-even: the small-to-fallback per-token price ratio below which
the gate costs less than always-fallback, and the prompt share of recovery tokens.
Cost per extra success is relative to small-only; a negative value means the policy is both
cheaper than small-only and more successful.
Fault-macro means; paired group bootstrap (2,000 draws, seed 42) over the same group list as
the registered intervals; ratios inside each draw.
"""

import argparse
import json
import zipfile
from pathlib import Path

from tools.analysis_v1.cost_analysis import bootstrap, macro
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import TERMINAL
from tools.modal_runner.dev_plan import verified_digest

ROOT = run.ROOT
EVIDENCE = ROOT / "docs/evidence/amendment6/eval"
PRICES = ROOT / "config/model_api_prices_v1.json"
POLICIES = ("small", "gate", "matched_random", "fallback", "hybrid", "repair")
ARMS = (("A", "original"), ("A", "structured"), ("B", "original"))


def price(usage, role):
    """Dollars for one call: tokens times the per-1M-token price of its role."""
    return (
        usage["prompt_tokens"] * role["input"] + usage["completion_tokens"] * role["output"]
    ) / 1e6


def episodes(rows, arm, calls, setting, prices):
    out = []
    for row in rows:
        if row["arm"] != arm or row["fault"] == TERMINAL or not row["exposed"]:
            continue
        base = f"calls/{setting}/{{role}}/{row['case_id']}/{row['fault']}/{arm}/{{policy}}.json"

        def usage(role, policy="standard", base=base):
            return json.loads(calls.read(base.format(role=role, policy=policy)))["response"][
                "usage"
            ]

        def dollars(role, policy="standard"):
            return price(usage(role, policy), prices[role])

        policies = row["policies"]
        small, fallback = dollars("small"), dollars("fallback")
        referred = row["route"] != "small"
        p = policies["matched_random"]["fallback_probability"]
        hybrid_calls = policies["hybrid"].get("model_calls", {"small_retry": 0, "fallback": 0})
        hybrid = (dollars("small", "hybrid") if hybrid_calls.get("small_retry") else 0.0) + (
            dollars("fallback", "hybrid") if hybrid_calls.get("fallback") else 0.0
        )
        small_usage, fallback_usage = usage("small"), usage("fallback")
        out.append(
            {
                "group": row["group"],
                "fault": row["fault"],
                "tokens": {
                    "small": small_usage["total_tokens"],
                    "fallback": fallback_usage["total_tokens"],
                    "gate_fallback": fallback_usage["total_tokens"] if referred else 0,
                    "prompt": small_usage["prompt_tokens"] + fallback_usage["prompt_tokens"],
                    "total": small_usage["total_tokens"] + fallback_usage["total_tokens"],
                },
                "success": {name: float(policies[name]["success"]) for name in POLICIES},
                "dollars": {
                    "small": small,
                    "fallback": fallback,
                    "gate": small + (fallback if referred else 0.0),
                    "matched_random": small + p * fallback,
                    "hybrid": hybrid,
                    "repair": 0.0,
                },
            }
        )
    return out


def metrics(records):
    m = {}
    for name in POLICIES:
        m[f"{name}.success"] = macro(records, lambda r, n=name: r["success"][n])
        m[f"{name}.dollars_per_1k_episodes"] = macro(
            records, lambda r, n=name: 1000 * r["dollars"][n]
        )
    cost = {name: m[f"{name}.dollars_per_1k_episodes"] for name in POLICIES}
    m["relative_cost.gate_vs_fallback"] = (
        cost["gate"] / cost["fallback"] if cost["fallback"] else None
    )
    m["relative_cost.small_vs_fallback"] = (
        cost["small"] / cost["fallback"] if cost["fallback"] else None
    )
    # Price-free view: with one per-token price for both models, the gate is cheaper than
    # always-fallback only while the small model's per-token price is below this ratio of the
    # fallback's (tokens summed over prompt and completion).
    small_tokens = macro(records, lambda r: r["tokens"]["small"])
    m["break_even_small_to_fallback_price_ratio"] = (
        (
            macro(records, lambda r: r["tokens"]["fallback"])
            - macro(records, lambda r: r["tokens"]["gate_fallback"])
        )
        / small_tokens
        if small_tokens
        else None
    )
    m["prompt_token_share"] = macro(records, lambda r: r["tokens"]["prompt"] / r["tokens"]["total"])
    for name in ("gate", "fallback", "hybrid"):
        delta = m[f"{name}.success"] - m["small.success"]
        m[f"dollars_per_1k_extra_successes.{name}"] = (
            1000 * (cost[name] - cost["small"]) / (1000 * delta) if delta > 0 else None
        )
    return m


def check_registered(records, summary, arm):
    saved = summary["fault_macro_rates"][arm]["gate"]["primary_successes"]
    if abs(macro(records, lambda r: r["success"]["gate"]) - saved) > 1e-12:
        raise ValueError(f"Recomputed gate success differs from the saved summary for {arm}.")


def analyse():
    table = run.read(PRICES)
    result = {
        "plan": "docs/research_track_v1/COST_ANALYSIS_PLAN_V1.md",
        "prices": table,
        "bfcl": {},
    }
    for pair, arm in ARMS:
        folder = EVIDENCE / pair
        for name in ("bfcl-rows.json", "bfcl-summary.json", f"{pair}-calls.zip"):
            verified_digest(folder / name)
        rows, summary = run.read(folder / "bfcl-rows.json"), run.read(folder / "bfcl-summary.json")
        setting = run.read(folder / "manifest.json")["bfcl_setting"]
        prices = {role: table["roles"][f"{pair}.{role}"] for role in ("small", "fallback")}
        with zipfile.ZipFile(folder / f"{pair}-calls.zip") as calls:
            records = episodes(rows, arm, calls, setting, prices)
        check_registered(records, summary, arm)
        result["bfcl"][f"{pair}.BFCL.{arm}"] = {
            "exposed_episodes": len(records),
            "metrics": bootstrap(records, metrics, {row["group"] for row in rows}),
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "docs/evidence/cost/price_sensitivity.json"
    )
    args = parser.parse_args()
    result = analyse()
    run.write_evidence(args.output, result)
    for arm, value in result["bfcl"].items():
        print(arm)
        for key, stat in value["metrics"].items():
            if stat["estimate"] is not None and "success" not in key:
                lo, hi = stat["ci95"] or (None, None)
                print(f"  {key:45s} {stat['estimate']:.4f}  [{lo:.4f}, {hi:.4f}]")


if __name__ == "__main__":
    main()
