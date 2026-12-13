"""Registered Amendment 10 analysis (CPU): an interface change whose repair is not stated.

docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_10_UNSTATED_CHANGE.md, tag prereg-amendment-10.
Written before the held-out rows were committed. 2,000 paired group-bootstrap draws (seed 42) over
the registered group list (every group of the committed A.BFCL.original rows), with the same draws
for the Amendment 10 episodes and the committed Amendment 9 held-out episodes.

  H10a (primary)  rescuable share on interface_change_unstated minus rescuable share on
                  Amendment 9's interface_change, same exposed cases: 95% interval above zero
  H10b            gate - matched random on interface_change_unstated: 95% interval above zero
  descriptive     every policy's success; AUROC of mean retry NLL for small-retry failure; capture;
                  split by first-call correctness (the committed Pair A repair outcome under a
                  transient rate limit); for each model's retry, whether it uses the new name,
                  drops the old one and keeps the rest of the first call
  check           every exposed re-send failed (checks.json)
"""

import argparse
import json
import math
import zipfile
from collections import Counter
from pathlib import Path

from tools.analysis_v1.amendment9_analysis import POLICIES, auroc, episode, mean
from tools.analysis_v1.cost_analysis import bootstrap
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import CHANGED, UNSTATED, digest
from tools.modal_runner.dev_plan import verified_digest

ROOT = run.ROOT
A = ROOT / "docs/evidence/amendment6/eval/A"
A9 = ROOT / "docs/evidence/amendment9/eval"
A10 = ROOT / "docs/evidence/amendment10/eval"
ARM = "original"


def renamed_argument(row):
    """(old, new) names: the first-call argument whose registered opaque name is in the schema."""
    initial = row["effective_initial"]
    props = row["error"]["details"]["updated_schema"]["parameters"]["properties"]
    found = [(old, "arg_" + digest(f"{initial['tool_name']}:{old}".encode())[:6])
             for old in initial["args"]]
    found = [(old, new) for old, new in found if new in props]
    if len(found) != 1:
        raise ValueError(f"Cannot identify the renamed argument of {row['case_id']}.")
    return found[0]


def retry_edits(rows, calls, role):
    """Whether each retry renames the argument, drops the old name and keeps the rest."""
    tally = Counter()
    for row in rows:
        name = f"calls/transient/{role}/{row['case_id']}/{UNSTATED}/{ARM}/standard.json"
        action = json.loads(calls.read(name))["response"]["action"]
        initial = row["effective_initial"]
        old, new = renamed_argument(row)
        tally["episodes"] += 1
        if action is None:
            continue
        same_tool = action["tool_name"] == initial["tool_name"]
        tally["same_tool"] += same_tool
        tally["renamed"] += same_tool and new in action["args"] and old not in action["args"]
        tally["kept_old_name"] += same_tool and old in action["args"]
        rest = {k: v for k, v in action["args"].items() if k != new}
        kept = {k: v for k, v in initial["args"].items() if k != old}
        tally["rest_unchanged"] += same_tool and rest == kept
    return dict(sorted(tally.items()))


def load(folder_a=A, folder_a9=A9, folder_a10=A10, rows_a_name="bfcl-rows.json",
         archive="A10-calls.zip"):
    verified_digest(folder_a / rows_a_name)
    verified_digest(folder_a9 / "transient-rows.json")
    for name in ("transient-rows.json", "checks.json", archive):
        verified_digest(folder_a10 / name)
    rows_a = run.read(folder_a / rows_a_name)
    rows_a9 = run.read(folder_a9 / "transient-rows.json")
    rows_a10 = run.read(folder_a10 / "transient-rows.json")
    checks = run.read(folder_a10 / "checks.json")
    if not checks["construction"]["valid"]:
        raise ValueError("A re-send passed: the registered run is invalid.")
    if {r["fault"] for r in rows_a10} != {UNSTATED} or {r["fault"] for r in rows_a9} != {CHANGED}:
        raise ValueError("The rows hold another fault.")
    groups = {r["group"] for r in rows_a}
    a9 = [episode(r, "A9") for r in rows_a9 if r["exposed"]]
    exposed10 = [r for r in rows_a10 if r["exposed"]]
    a10 = [episode(r, "A10") for r in exposed10]
    if {r["case_id"] for r in a9} != {r["case_id"] for r in a10}:
        raise ValueError("Amendments 9 and 10 exposed different cases.")
    first_correct = {r["case_id"]: bool(r["policies"]["repair"]["success"]) for r in rows_a
                     if r["arm"] == ARM and r["fault"] == "rate_limit" and r["exposed"]}
    calls = zipfile.ZipFile(folder_a10 / archive)
    for r in a10:
        r["first_correct"] = first_correct[r["case_id"]]
        name = f"calls/transient/small/{r['case_id']}/{UNSTATED}/{ARM}/standard.json"
        response = json.loads(calls.read(name))["response"]
        nll = response["nll"]
        ok = response["action"] is not None and type(nll) in (int, float) and math.isfinite(nll)
        r["nll"] = nll if ok else None
    for r in a9:
        r["first_correct"] = first_correct[r["case_id"]]
    edits = {role: retry_edits(exposed10, calls, role) for role in ("small", "fallback")}
    return a9, a10, groups, checks, edits


def metrics(records):
    a9 = [r for r in records if r["source"] == "A9"]
    a10 = [r for r in records if r["source"] == "A10"]
    m = {"A9.rescuable": mean(a9, lambda r: r["rescuable"])}
    for label, subset in (("all", a10), ("correct_first", [r for r in a10 if r["first_correct"]]),
                          ("wrong_first", [r for r in a10 if not r["first_correct"]])):
        for name in (*POLICIES, "rescuable"):
            m[f"{label}.{name}"] = mean(subset, lambda r, n=name: r[n])
        m[f"{label}.gate_minus_random"] = mean(subset, lambda r: r["gate"] - r["matched_random"])
        m[f"{label}.oracle_minus_random"] = mean(
            subset, lambda r: r["oracle"] - r["matched_random"]
        )
    head = m["all.oracle_minus_random"]
    m["all.capture"] = m["all.gate_minus_random"] / head if head else None
    m["all.auroc"] = auroc(a10)
    m["H10a.rescuable_A10_minus_A9"] = (
        None if m["A9.rescuable"] is None or m["all.rescuable"] is None
        else m["all.rescuable"] - m["A9.rescuable"]
    )
    m["all.small_minus_A9_small"] = (
        None if not a9 or not a10
        else mean(a10, lambda r: r["small"]) - mean(a9, lambda r: r["small"])
    )
    return m


def supported(stat):
    return stat["ci95"] is not None and stat["ci95"][0] > 0


def counts(a10):
    out = {"exposed": len(a10)}
    for label, subset in (("correct_first", [r for r in a10 if r["first_correct"]]),
                          ("wrong_first", [r for r in a10 if not r["first_correct"]])):
        out[label] = {name: int(sum(r[name] for r in subset)) for name in (*POLICIES, "rescuable")}
        out[label]["episodes"] = len(subset)
    return out


def analyse(folder_a=A, folder_a9=A9, folder_a10=A10, **names):
    a9, a10, groups, checks, edits = load(folder_a, folder_a9, folder_a10, **names)
    stats = bootstrap(a9 + a10, metrics, groups)
    return {
        "registration": "docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_10_UNSTATED_CHANGE.md",
        "status": "registered analysis (H10a primary, H10b); the rest descriptive",
        "checks": checks, "counts": counts(a10), "retry_edits": edits, "metrics": stats,
        "decisions": {
            "H10a_primary": {"supported": supported(stats["H10a.rescuable_A10_minus_A9"])},
            "H10b": {"supported": supported(stats["all.gate_minus_random"])},
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "docs/evidence/amendment10/analysis.json"
    )
    args = parser.parse_args()
    result = analyse()
    run.write_evidence(args.output, result)
    print(json.dumps({"counts": result["counts"], "retry_edits": result["retry_edits"]}, indent=1))
    for key, s in result["metrics"].items():
        if s["estimate"] is None:
            continue
        lo, hi = s["ci95"] or (math.nan, math.nan)
        scale = 1 if key.endswith(("auroc", "capture")) else 100
        print(f"  {key:36s} {scale * s['estimate']:+8.2f}  [{scale * lo:+.2f}, {scale * hi:+.2f}]")
    print(result["decisions"])


if __name__ == "__main__":
    main()
