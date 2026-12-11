"""N2 risk-controlled cutoff (CPU) per docs/research_track_v1/N2_RISK_CONTROLLED_CUTOFF_V1.md.

Post-hoc (held-out results were known); procedure and parameters fixed in that plan first.
Learn then Test on development case groups: silent-failure risk (the gate keeps a small
retry that fails the primary endpoint), Hoeffding-Bentkus p-values, fixed-sequence testing
from the strictest cutoff, delta 0.10. The chosen cutoffs are applied once to the saved
held-out responses. No model request is sent.
"""

import argparse
import json
import zipfile
from collections import defaultdict
from math import ceil, comb, e, exp, inf, log
from pathlib import Path

from tools.analysis_v1.cost_analysis import bootstrap, gate_at_cutoff, macro
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import TERMINAL
from tools.modal_runner.dev_plan import verified_digest

ROOT = run.ROOT
EVIDENCE = ROOT / "docs/evidence/amendment6"
DELTA = 0.10
ALPHAS = (0.10, 0.15, 0.20, 0.25, 0.30)
ARMS = (
    ("A", "original", "transient"),
    ("A", "structured", "transient"),
    ("B", "original", "persistent"),
)


def records(rows, arm, calls, setting):
    """Exposed recoverable episodes with the retry score (None when the gate must refer)."""
    out = []
    for row in rows:
        if row["arm"] != arm or row["fault"] == TERMINAL or not row["exposed"]:
            continue
        name = f"calls/{setting}/small/{row['case_id']}/{row['fault']}/{arm}/standard.json"
        nll = (
            None if row["route"] == "mandatory" else json.loads(calls.read(name))["response"]["nll"]
        )
        policies = row["policies"]
        out.append(
            {
                "group": row["group"],
                "fault": row["fault"],
                "nll": nll,
                "route": row["route"],
                "small_ok": float(policies["small"]["success"]),
                "fallback_ok": float(policies["fallback"]["success"]),
                "gate_ok": float(policies["gate"]["success"]),
                "seconds": {"small": 0.0, "fallback": 0.0},
            }
        )
    return out


def route(record, cutoff):
    if record["nll"] is None:
        return "mandatory"
    return "optional" if record["nll"] > cutoff else "small"


def check_routes(rs, cutoff, what):
    """At the frozen cutoff the recomputed routes must equal the saved ones."""
    for r in rs:
        if route(r, cutoff) != r["route"]:
            raise ValueError(f"{what}: recomputed route differs from the saved one")


def silent(record, cutoff):
    return float(route(record, cutoff) == "small" and not record["small_ok"])


def group_losses(rs, cutoff):
    by_group = defaultdict(list)
    for r in rs:
        by_group[r["group"]].append(silent(r, cutoff))
    return [sum(v) / len(v) for v in by_group.values()]


def hb_pvalue(losses, alpha):
    """Hoeffding-Bentkus p-value for H0: mean loss > alpha, losses in [0, 1]."""
    n = len(losses)
    risk = sum(losses) / n
    a = min(risk, alpha)

    def h(x, y):
        left = 0.0 if x == 0 else x * log(x / y)
        return left + (1 - x) * log((1 - x) / (1 - y))

    hoeffding = exp(-n * h(a, alpha))
    k = ceil(n * risk - 1e-12)
    bentkus = e * sum(comb(n, i) * alpha**i * (1 - alpha) ** (n - i) for i in range(k + 1))
    return min(hoeffding, bentkus, 1.0)


def learn_then_test(dev, alpha, delta=DELTA):
    """Fixed-sequence test from the strictest cutoff; return the largest rejected cutoff."""
    candidates = [-inf] + sorted({r["nll"] for r in dev if r["nll"] is not None}) + [inf]
    chosen, tested = None, []
    for cutoff in candidates:
        p = hb_pvalue(group_losses(dev, cutoff), alpha)
        tested.append(p)
        if p > delta:
            break
        chosen = cutoff
    return chosen, len(tested)


def number(x):
    return None if x is None else ("-inf" if x == -inf else "inf" if x == inf else x)


def held_out(rs, cutoff, groups):
    """Held-out metrics for one cutoff, with the registered group bootstrap."""
    scored = gate_at_cutoff(rs, cutoff)
    weights = defaultdict(int)
    for r in rs:
        weights[r["group"]] += 1
    for r in scored:
        r["weight"] = 1 / weights[r["group"]]
        r["silent"] = silent(r, cutoff)

    def point(sample):
        mass = sum(r["weight"] for r in sample)
        return {
            "silent_failure_risk": sum(r["weight"] * r["silent"] for r in sample) / mass
            if mass
            else None,
            "referral_rate": macro(sample, lambda r: r["curve_referred"]),
            "gate.success": macro(sample, lambda r: r["curve_gate"]),
            "matched_random.success": macro(sample, lambda r: r["curve_random"]),
            "gate_minus_random": macro(sample, lambda r: r["curve_gate"] - r["curve_random"]),
        }

    return bootstrap(scored, point, groups)


def arm_result(pair, arm, setting):
    dev_folder, eval_folder = EVIDENCE / "dev" / pair, EVIDENCE / "eval" / pair
    dev_rows_path, eval_rows_path = (
        dev_folder / f"{setting}-rows.json",
        eval_folder / "bfcl-rows.json",
    )
    for path in (
        dev_rows_path,
        eval_rows_path,
        dev_folder / f"{pair}-calls.zip",
        eval_folder / f"{pair}-calls.zip",
        eval_folder / "bfcl-summary.json",
    ):
        verified_digest(path)
    frozen = run.read(eval_folder / "bfcl-summary.json")["cutoffs"][arm]["gate"]["cutoff"]
    eval_rows = run.read(eval_rows_path)
    with zipfile.ZipFile(dev_folder / f"{pair}-calls.zip") as calls:
        dev = records(run.read(dev_rows_path), arm, calls, setting)
    with zipfile.ZipFile(eval_folder / f"{pair}-calls.zip") as calls:
        test = records(eval_rows, arm, calls, setting)
    check_routes(dev, frozen, f"{pair}.{arm} development")
    check_routes(test, frozen, f"{pair}.{arm} held-out")
    gate = macro(test, lambda r: r["gate_ok"])
    if abs(macro(gate_at_cutoff(test, frozen), lambda r: r["curve_gate"]) - gate) > 1e-12:
        raise ValueError(f"{pair}.{arm}: recomputed gate success differs at the frozen cutoff")
    groups = {row["group"] for row in eval_rows}

    def dev_summary(cutoff):
        losses = group_losses(dev, cutoff)
        return {
            "silent_failure_risk": sum(losses) / len(losses),
            "referral_rate": macro(dev, lambda r: float(route(r, cutoff) != "small")),
        }

    out = {
        "setting": setting,
        "development_groups": len({r["group"] for r in dev}),
        "development_episodes": len(dev),
        "held_out_episodes": len(test),
        "registered_25pct": {
            "cutoff": frozen,
            "development": dev_summary(frozen),
            "held_out": held_out(test, frozen, groups),
        },
        "alphas": {},
    }
    for alpha in ALPHAS:
        cutoff, tested = learn_then_test(dev, alpha)
        entry = {
            "certified": cutoff is not None,
            "cutoff": number(cutoff),
            "cutoffs_tested": tested,
        }
        if cutoff is not None:
            ho = held_out(test, cutoff, groups)
            entry |= {
                "development": dev_summary(cutoff),
                "held_out": ho,
                "held_out_risk_within_alpha": ho["silent_failure_risk"]["estimate"] <= alpha,
            }
        out["alphas"][str(alpha)] = entry
    return out


def analyse():
    return {
        "plan": "docs/research_track_v1/N2_RISK_CONTROLLED_CUTOFF_V1.md",
        "status": "post-hoc (held-out results were known; procedure fixed in the plan first)",
        "delta": DELTA,
        "alphas": list(ALPHAS),
        "arms": {
            f"{pair}.BFCL.{arm}": arm_result(pair, arm, setting) for pair, arm, setting in ARMS
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "docs/evidence/n2/risk_cutoff.json")
    args = parser.parse_args()
    result = analyse()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    run.write_evidence(args.output, result)
    for name, arm in result["arms"].items():
        print(f"{name}  dev groups {arm['development_groups']}")
        rows = [("25% rule", arm["registered_25pct"])] + [
            (f"a={a}", v) for a, v in arm["alphas"].items()
        ]
        for label, v in rows:
            if "held_out" not in v:
                print(f"  {label:9s} not certified")
                continue
            h = v["held_out"]
            risk, ref, gain = (
                h[k] for k in ("silent_failure_risk", "referral_rate", "gate_minus_random")
            )
            print(
                f"  {label:9s} dev ref {v['development']['referral_rate']:.2f}  held-out risk "
                f"{risk['estimate']:.3f} [{risk['ci95'][0]:.3f}, {risk['ci95'][1]:.3f}]  ref "
                f"{ref['estimate']:.2f}  gate {h['gate.success']['estimate']:.3f}  gate-rand "
                f"{100 * gain['estimate']:+.2f} "
                f"[{100 * gain['ci95'][0]:+.2f}, {100 * gain['ci95'][1]:+.2f}]"
            )


if __name__ == "__main__":
    main()
