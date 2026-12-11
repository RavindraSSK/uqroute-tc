"""Exploratory signal comparison (CPU): which single-sample retry signal best predicts retry failure?

Not preregistered; run after the held-out results were seen. Reported as exploratory.
Signals, all computed from the saved small-model retry (higher value = more likely to fail):
  mean_nll        mean chosen-token NLL (the registered gate signal)
  max_surprisal   largest chosen-token NLL
  sequence_nll    summed chosen-token NLL
  mean_entropy    mean entropy over the saved top-5 alternatives (truncated, not renormalized)
  length          number of visible generated tokens (a length-only baseline)
Population: scored retries (parsed call, advertised tool, finite NLL), as for the gate.
Outcome: the small retry fails the registered primary endpoint.
Intervals: 2,000 paired bootstrap draws, seed 42, resampling whole case groups (BFCL) or tasks
(ToolMisuseBench), with shared draws across signals.
"""

import argparse
import json
import math
import zipfile
from collections import defaultdict
from pathlib import Path
from random import Random

from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import TERMINAL, advertised, load_panel
from tools.modal_runner.dev_plan import verified_digest
from uqroute_tc.inference.pilot import token_evidence

ROOT = run.ROOT
EVIDENCE = ROOT / "docs/evidence"
DRAWS, SEED = 2000, 42
SIGNALS = ("mean_nll", "max_surprisal", "sequence_nll", "mean_entropy", "length")
BFCL_ARMS = (
    ("A.BFCL.original", "amendment6/eval/A", "A-calls.zip", "bfcl-rows.json", "original"),
    ("A.BFCL.structured", "amendment6/eval/A", "A-calls.zip", "bfcl-rows.json", "structured"),
    ("N1.A.BFCL.stripped", "n1/eval", "n1-eval-calls.zip", "transient-rows.json", "stripped"),
    ("B.BFCL.original", "amendment6/eval/B", "B-calls.zip", "bfcl-rows.json", "original"),
)


def signals(choice):
    """All signals from one saved completion, using the registered visible-token alignment."""
    evidence = token_evidence(choice)
    if not evidence["valid"]:
        return None
    count = evidence["visible_token_count"]
    tokens = choice["logprobs"]["content"][:count]
    entropies = []
    for token in tokens:
        probabilities = [math.exp(alt["logprob"]) for alt in token.get("top_logprobs") or []]
        entropies.append(-sum(p * math.log(p) for p in probabilities if p > 0))
    return {"mean_nll": evidence["mean_token_nll"], "max_surprisal": evidence["max_token_surprisal"],
            "sequence_nll": evidence["sequence_nll"], "mean_entropy": sum(entropies) / len(entropies),
            "length": float(count)}


def bfcl_records(folder, archive, rows_name, arm, schemas):
    path = EVIDENCE / folder
    for name in (rows_name, archive):
        verified_digest(path / name)
    setting = "transient" if rows_name.startswith("transient") else run.read(path / "manifest.json")["bfcl_setting"]
    calls = zipfile.ZipFile(path / archive)
    out = []
    for row in run.read(path / rows_name):
        if row["arm"] != arm or row["fault"] == TERMINAL or not row["exposed"]:
            continue
        saved = json.loads(calls.read(f"calls/{setting}/small/{row['case_id']}/{row['fault']}/{arm}/standard.json"))
        response = saved["response"]
        nll = response["nll"]
        if (response["action"] is None or not advertised(schemas[row["case_id"]], response["action"])
                or type(nll) not in (int, float) or not math.isfinite(nll)):
            continue
        values = signals(response["choice"])
        if values is None:
            continue
        out.append({"group": row["group"], "failed": not row["policies"]["small"]["success"], **values})
    return out


def toolmisuse_records():
    path = EVIDENCE / "amendment6/eval/A/toolmisusebench-records.json"
    verified_digest(path)
    out = []
    for record in run.read(path)["small"]:
        retry = record["retry"]
        if retry is None or retry["action"] is None or retry["nll"] is None:
            continue
        values = signals(retry["choice"])
        if values is None:
            continue
        out.append({"group": record["task_id"], "failed": not record["small"]["success"], **values})
    return out


def auroc(records, signal):
    failed = [r[signal] for r in records if r["failed"]]
    passed = [r[signal] for r in records if not r["failed"]]
    if not failed or not passed:
        return None
    return sum((f > p) + 0.5 * (f == p) for f in failed for p in passed) / (len(failed) * len(passed))


def percentile(values, p):
    ordered = sorted(values)
    return ordered[round((len(ordered) - 1) * p)]


def compare(records):
    by_group = defaultdict(list)
    for record in records:
        by_group[record["group"]].append(record)
    groups = sorted(by_group)

    def point(sample):
        values = {signal: auroc(sample, signal) for signal in SIGNALS}
        for signal in SIGNALS[1:]:
            a, b = values[signal], values["mean_nll"]
            values[f"{signal}-mean_nll"] = None if a is None or b is None else a - b
        return values

    estimate = point(records)
    rng = Random(SEED)
    draws = [point([r for g in rng.choices(groups, k=len(groups)) for r in by_group[g]]) for _ in range(DRAWS)]
    result = {}
    for key, value in estimate.items():
        values = [d[key] for d in draws if d[key] is not None]
        result[key] = {"estimate": value, "ci95": [percentile(values, .025), percentile(values, .975)] if values else None}
    return {"scored_retries": len(records), "failures": sum(r["failed"] for r in records),
            "groups": len(groups), "auroc": result}


def analyse(wheel):
    _, cases = load_panel(ROOT / "config/bfcl_multiturn_panel_v1.json", wheel, run.PANEL_SHA, "evaluation")
    schemas = {case.case_id: case.schemas for case in cases}
    result = {"status": "exploratory (not preregistered; run after held-out results were seen)",
              "signals": list(SIGNALS), "arms": {}}
    for name, folder, archive, rows_name, arm in BFCL_ARMS:
        result["arms"][name] = compare(bfcl_records(folder, archive, rows_name, arm, schemas))
    result["arms"]["A.ToolMisuseBench.original"] = compare(toolmisuse_records())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, default=ROOT / "inputs/amendment6/bfcl_eval-2026.3.23-py3-none-any.whl")
    parser.add_argument("--output", type=Path, default=EVIDENCE / "exploratory/signal_comparison.json")
    args = parser.parse_args()
    result = analyse(args.wheel)
    run.write_evidence(args.output, result)
    for arm, value in result["arms"].items():
        print(arm, value["scored_retries"], "retries,", value["failures"], "failures")
        for signal in SIGNALS:
            a = value["auroc"][signal]
            print(f"   {signal:14s} {a['estimate']:.3f} [{a['ci95'][0]:.3f}, {a['ci95'][1]:.3f}]" if a["estimate"] is not None else f"   {signal}: n/a")


if __name__ == "__main__":
    main()
