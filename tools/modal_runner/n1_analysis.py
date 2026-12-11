"""N1 analysis (CPU): does the gate's value depend on the tool error text?

Implements docs/research_track_v1/N1_ERROR_MESSAGE_ABLATION_PREREG.md on saved held-out data:
- gate gain: fault-macro mean of (gate − expected matched random) over exposed recoverable episodes
- AUROC: mean small-retry NLL ranking small-retry failure (registered primary endpoint), over
  scored retries (parsed, advertised tool, finite NLL); higher NLL predicts failure
- contrasts: stripped − original (primary), structured − original, structured − stripped
- 2,000 paired percentile bootstrap draws, seed 42, resampling whole connected case groups with
  shared draws across faults and conditions
Dependence on error text is claimed only if the stripped − original gate-gain interval lies wholly
below zero. AUROC is the mechanism check.
"""

import argparse
import json
import zipfile
from collections import defaultdict
from math import isfinite
from pathlib import Path
from random import Random

from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import RECOVERABLE, TERMINAL, advertised, load_panel

from .dev_plan import verified_digest

ROOT = run.ROOT
DRAWS, SEED = 2000, 42
CONDITIONS = ("original", "structured", "stripped")
CONTRASTS = (("stripped", "original"), ("structured", "original"), ("structured", "stripped"))


class Calls:
    """Read saved small-retry calls from a calls/ directory or a calls zip."""

    def __init__(self, source):
        self.source = Path(source)
        self.zip = zipfile.ZipFile(self.source) if self.source.suffix == ".zip" else None

    def read(self, key):
        name = f"calls/{key}.json"
        if self.zip is not None:
            return json.loads(self.zip.read(name))
        return json.loads((self.source.parent / name if self.source.name == "calls" else self.source / name)
                          .read_text(encoding="utf-8"))


def episodes(rows, condition, calls, schemas, setting):
    """One record per exposed recoverable episode with the gate, random, small outcome and retry NLL."""
    result = []
    for row in rows:
        if row["arm"] != condition or row["fault"] == TERMINAL or not row["exposed"]:
            continue
        policies = row["policies"]
        saved = calls.read(f"{setting}/small/{row['case_id']}/{row['fault']}/{condition}/standard")
        response = saved["response"]
        nll = response["nll"]
        scored = (response["action"] is not None and advertised(schemas[row["case_id"]], response["action"])
                  and type(nll) in (int, float) and isfinite(nll))
        result.append({
            "case_id": row["case_id"], "group": row["group"], "fault": row["fault"],
            "gate": float(policies["gate"]["success"]), "matched_random": float(policies["matched_random"]["success"]),
            "small_success": bool(policies["small"]["success"]), "nll": nll if scored else None,
        })
    return result


def gate_gain(records):
    per_fault = defaultdict(list)
    for record in records:
        per_fault[record["fault"]].append(record["gate"] - record["matched_random"])
    if set(per_fault) != set(RECOVERABLE):
        return None
    return sum(sum(values) / len(values) for values in per_fault.values()) / len(RECOVERABLE)


def auroc(records):
    failures = [r["nll"] for r in records if r["nll"] is not None and not r["small_success"]]
    successes = [r["nll"] for r in records if r["nll"] is not None and r["small_success"]]
    if not failures or not successes:
        return None
    wins = sum((f > s) + 0.5 * (f == s) for f in failures for s in successes)
    return wins / (len(failures) * len(successes))


def percentile(values, p):
    ordered = sorted(values)
    return ordered[round((len(ordered) - 1) * p)]


def analyse(by_condition):
    groups = sorted({record["group"] for records in by_condition.values() for record in records})
    indexed = {condition: defaultdict(list) for condition in by_condition}
    for condition, records in by_condition.items():
        for record in records:
            indexed[condition][record["group"]].append(record)

    def metrics(chosen):
        out = {}
        for condition in by_condition:
            sample = [record for group in chosen for record in indexed[condition][group]]
            out[condition] = {"gate_gain": gate_gain(sample), "auroc": auroc(sample)}
        return out

    point = metrics(groups)
    rng = Random(SEED)
    draws = [metrics(rng.choices(groups, k=len(groups))) for _ in range(DRAWS)]

    def interval(get):
        values = [v for v in (get(d) for d in draws) if v is not None]
        return [percentile(values, 0.025), percentile(values, 0.975)] if values else None

    conditions = {
        condition: {
            name: {"estimate": point[condition][name], "ci95": interval(lambda d, c=condition, n=name: d[c][n])}
            for name in ("gate_gain", "auroc")
        } | {
            "exposed_episodes": len(by_condition[condition]),
            "scored_retries": sum(r["nll"] is not None for r in by_condition[condition]),
        }
        for condition in by_condition
    }
    contrasts = {}
    for left, right in CONTRASTS:
        if left not in by_condition or right not in by_condition:
            continue
        key = f"{left}-{right}"
        contrasts[key] = {}
        for name in ("gate_gain", "auroc"):
            def diff(d, n=name):
                a, b = d[left][n], d[right][n]
                return None if a is None or b is None else a - b
            estimate = diff(point)
            contrasts[key][name] = {"estimate": estimate, "ci95": interval(diff)}
    decision = None
    primary = contrasts.get("stripped-original", {}).get("gate_gain")
    if primary and primary["ci95"]:
        low, high = primary["ci95"]
        decision = ("depends_on_error_text" if high < 0 else
                    "gate_better_without_error_text" if low > 0 else "no_detected_dependence")
    return {"conditions": conditions, "contrasts": contrasts, "primary_decision": decision,
            "bootstrap": {"draws": DRAWS, "seed": SEED, "groups": len(groups)}}


def load(pair_a_eval, n1_eval, wheel):
    """Pair A original/structured from the committed held-out run; stripped from the N1 run."""
    _, cases = load_panel(ROOT / "config/bfcl_multiturn_panel_v1.json", wheel, run.PANEL_SHA, "evaluation")
    schemas = {case.case_id: case.schemas for case in cases}
    a_rows_path = pair_a_eval / "bfcl-rows.json"
    verified_digest(a_rows_path)
    a_rows = run.read(a_rows_path)
    a_calls = Calls(pair_a_eval / "A-calls.zip") if (pair_a_eval / "A-calls.zip").is_file() else Calls(pair_a_eval)
    by_condition = {c: episodes(a_rows, c, a_calls, schemas, "transient") for c in ("original", "structured")}
    if n1_eval is not None:
        n1_rows_path = n1_eval / "transient-rows.json"
        verified_digest(n1_rows_path)
        n1_calls = (Calls(n1_eval / "n1-eval-calls.zip") if (n1_eval / "n1-eval-calls.zip").is_file()
                    else Calls(n1_eval))
        by_condition["stripped"] = episodes(run.read(n1_rows_path), "stripped", n1_calls, schemas, "transient")
        pairs = {c: {(r["case_id"], r["fault"]) for r in by_condition[c]} for c in ("original", "stripped")}
        if pairs["original"] != pairs["stripped"]:
            raise ValueError("Stripped and original exposed episodes differ; they share initial requests.")
    return by_condition


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair-a-eval", type=Path, default=ROOT / "docs/evidence/amendment6/eval/A")
    parser.add_argument("--n1-eval", type=Path, help="Downloaded outputs/n1/eval or docs/evidence/n1/eval")
    parser.add_argument("--wheel", type=Path, default=ROOT / "inputs/amendment6/bfcl_eval-2026.3.23-py3-none-any.whl")
    parser.add_argument("--output", type=Path, default=ROOT / "docs/evidence/n1/analysis.json")
    args = parser.parse_args()
    result = analyse(load(args.pair_a_eval, args.n1_eval, args.wheel))
    if args.n1_eval is not None:
        run.write_evidence(args.output, result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
