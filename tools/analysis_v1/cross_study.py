"""Cross-study comparison (CPU): the original BFCL study and its preregistered replications.

Not preregistered; written after every result was known. Reported as exploratory. It puts the
original Qwen2.5-7B -> Qwen2.5-14B-AWQ BFCL study (results-v1) next to Pairs A, B and C on the
same 78 evaluation cases and asks one question: does the gate's gain over matched random track
the headroom a perfect router would have?

Per BFCL arm, over exposed recoverable episodes (fault-macro, as registered):
  rates        small, fallback, gate, matched random, repair, hybrid, oracle
  registered   gate - matched random as committed in each study's summary (seed 42, 2,000 draws)
  headroom     oracle - matched random: what a perfect router would add over random referral
  capture      (gate - matched random) / headroom
  rescuable    small retry fails and the fallback succeeds
Every study's per-episode rows are committed, so headroom, capture and rescuable get 2,000 paired
group-bootstrap intervals (seed 42, the registered group list). The original study's rows come
from its archive (docs/evidence/original), which must match the SHA-256 its pinned summary
recorded and must contain that same summary.

It also copies, unchanged, the earlier RobustBench-TC post-fault results (held-out v1; a different
endpoint, panel and bootstrap seed 1729) so the paper has one source for every earlier study.
"""

import argparse
import json
import zipfile
from pathlib import Path

from tools.analysis_v1.cost_analysis import bootstrap, macro
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import RECOVERABLE, TERMINAL
from tools.modal_runner.dev_plan import verified_digest

ROOT = run.ROOT
EVIDENCE = ROOT / "docs/evidence"
POLICIES = ("small", "fallback", "gate", "matched_random", "repair", "hybrid", "oracle")
TOLERANCE = 1e-12

# Files without a committed sidecar are pinned here (SHA-256 of the committed bytes).
ORIGINAL = EVIDENCE / "bfcl_evaluation_v1.json"
ORIGINAL_SHA256 = "8880541c1a4f5bba4fd118d13515cf2e1b249a9e7857a0219ebdc89237c1c532"
ARCHIVE = EVIDENCE / "original/uqroute_bfcl_evaluation.zip"
HELD_OUT = EVIDENCE / "held_out_summary_metrics_v1.json"
HELD_OUT_SHA256 = "faf33c02b6ff5596a7e4ba6137c44788297536ed6aff31e824865bba465d0535"

STUDIES = (
    {
        "id": "original",
        "label": "Original (Qwen2.5-7B -> Qwen2.5-14B-AWQ)",
        "tag": "results-v1 (BFCL_MULTITURN_RECOVERY_RESULTS_V1.md)",
        "folder": None,
        "arms": ("original", "structured"),
    },
    {
        "id": "A",
        "label": "Pair A (Qwen3-8B -> Qwen3-32B-AWQ)",
        "tag": "results-heldout-v1",
        "folder": "amendment6/eval/A",
        "arms": ("original", "structured"),
    },
    {
        "id": "B",
        "label": "Pair B (Llama-3.1-8B -> Gemma-3-27B)",
        "tag": "results-heldout-v1",
        "folder": "amendment6/eval/B",
        "arms": ("original",),
    },
    {
        "id": "C",
        "label": "Pair C (Qwen3-8B -> Qwen2.5-72B-Instruct-AWQ)",
        "tag": "results-amendment-7",
        "folder": "amendment7/eval/C",
        "arms": ("original", "structured"),
    },
)


def pinned(path, sha256):
    actual = run.digest(path.read_bytes())
    if actual != sha256:
        raise ValueError(f"{path.name}: SHA-256 {actual} does not match the pinned {sha256}")
    return run.read(path)


def derived(rates, registered=None):
    """Headroom and capture from fault-macro rates (and the registered gate gain, if given)."""
    gain = rates["gate"] - rates["matched_random"]
    if registered is not None and abs(gain - registered) > TOLERANCE:
        raise ValueError(f"gate - matched random {gain} differs from the registered {registered}")
    headroom = rates["oracle"] - rates["matched_random"]
    return {
        "gate_minus_matched_random": gain,
        "headroom.oracle_minus_matched_random": headroom,
        "capture": gain / headroom if headroom > 0 else None,
        "fallback_minus_small": rates["fallback"] - rates["small"],
        "rescuable": rates["oracle"] - rates["small"],
    }


def summary_rates(summary, arm):
    """Fault-macro primary success per policy, recomputed from the per-fault counts."""
    faults = summary["by_arm_and_fault"][arm]
    if set(faults) != set(RECOVERABLE):
        raise ValueError(f"{arm}: faults {sorted(faults)} are not the recoverable set")
    rates = {}
    for policy in POLICIES:
        rates[policy] = sum(
            v["policies"][policy]["primary_successes"] / v["exposed"] for v in faults.values()
        ) / len(faults)
        saved = summary["fault_macro_rates"][arm][policy]["primary_successes"]
        if abs(rates[policy] - saved) > TOLERANCE:
            raise ValueError(f"{arm} {policy}: per-fault counts give {rates[policy]}, not {saved}")
    return rates


def registered(summary, arm):
    value = summary["paired_primary_intervals"][f"{arm}:gate-matched_random"]["overall"]
    return {"estimate": value["difference"], "ci95": value["interval"]}


def episodes(rows, arm):
    out = []
    for r in rows:
        if r["arm"] != arm or not r["exposed"] or r["fault"] == TERMINAL:
            continue
        out.append(
            {"group": r["group"], "fault": r["fault"]}
            | {p: float(r["policies"][p]["success"]) for p in POLICIES}
        )
    return out


def row_metrics(records):
    rates = {p: macro(records, lambda r, p=p: r[p]) for p in POLICIES}
    if any(v is None for v in rates.values()):
        return {}
    return {f"{p}.success": v for p, v in rates.items()} | derived(rates)


def original_archive():
    """The original study's committed archive: its sidecar must match the SHA-256 that the
    pinned summary recorded, and its own summary must equal the pinned one."""
    sidecar = ARCHIVE.with_suffix(ARCHIVE.suffix + ".sha256")
    digest = run.digest(ARCHIVE.read_bytes())
    if sidecar.read_text(encoding="utf-8") != f"{digest}  {ARCHIVE.name}\n":
        raise ValueError(f"{ARCHIVE.name}: sidecar does not match the archive")
    summary = pinned(ORIGINAL, ORIGINAL_SHA256)
    if digest != summary["archive"]["sha256"]:
        raise ValueError(f"{ARCHIVE.name}: not the archive the pinned summary was scored from")
    with zipfile.ZipFile(ARCHIVE) as archive:
        inner = json.loads(archive.read("transient-summary.json"))
        rows = json.loads(archive.read("transient-rows.json"))
    for key in ("fault_macro_rates", "paired_primary_intervals", "by_arm_and_fault"):
        if inner[key] != summary[key]:
            raise ValueError(f"{ARCHIVE.name}: its {key} differs from the pinned summary")
    return summary, rows


def original_study(study):
    summary, rows = original_archive()
    return {"archive_sha256": summary["archive"]["sha256"], "arms": arms_from(study, summary, rows)}


def arms_from(study, summary, rows):
    groups = {r["group"] for r in rows}
    arms = {}
    for arm in study["arms"]:
        rates = summary_rates(summary, arm)
        gate = registered(summary, arm)
        records = episodes(rows, arm)
        intervals = bootstrap(records, row_metrics, groups)
        for policy in POLICIES:
            if abs(intervals[f"{policy}.success"]["estimate"] - rates[policy]) > TOLERANCE:
                raise ValueError(f"{study['id']} {arm} {policy}: rows disagree with the summary")
        arms[arm] = {
            "exposed": len(records),
            "rates": rates,
            "registered_gate_minus_matched_random": gate,
            "derived": derived(rates, gate["estimate"]),
            "intervals": {k: v for k, v in intervals.items() if not k.endswith(".success")},
        }
    return arms


def replication(study):
    folder = EVIDENCE / study["folder"]
    summary_path = folder / "bfcl-summary.json"
    rows_path = folder / "bfcl-rows.json"
    verified_digest(summary_path)
    verified_digest(rows_path)
    return {"arms": arms_from(study, run.read(summary_path), run.read(rows_path))}


def robustbench_tc():
    """The earlier post-fault RobustBench-TC study, copied unchanged (different endpoint)."""
    held_out = pinned(HELD_OUT, HELD_OUT_SHA256)["recovery"]
    out = {"bootstrap": held_out["bootstrap"], "fallback": "Qwen2.5-14B-AWQ", "models": {}}
    for model, value in held_out["models"].items():
        out["models"][model] = {}
        for panel, p in value["panels"].items():
            gate = p["paired_intervals"]["gate_vs_random"]
            out["models"][model][panel] = {
                "episodes": p["episodes"],
                "groups": p["groups"],
                "small_only_correct": p["small_only_correct"],
                "gated_correct": p["gated_correct"],
                "always_fallback_correct": p["always_fallback_correct"],
                "gated_fallback_calls": p["gated_fallback_calls"],
                "gate_minus_matched_random": {
                    "estimate": gate["point"],
                    "ci95": gate["interval_95_percentile"],
                },
            }
    return out


def analyse():
    result = {
        "status": "exploratory (not preregistered; written after every result was known)",
        "bootstrap": {"draws": 2000, "seed": 42, "groups": "registered group list"},
        "studies": {},
    }
    for study in STUDIES:
        body = original_study(study) if study["folder"] is None else replication(study)
        result["studies"][study["id"]] = {"label": study["label"], "tag": study["tag"]} | body
    result["robustbench_tc_postfault"] = robustbench_tc()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=EVIDENCE / "exploratory/cross_study.json")
    args = parser.parse_args()
    result = analyse()
    run.write_evidence(args.output, result)
    for sid, study in result["studies"].items():
        for arm, a in study["arms"].items():
            d, g = a["derived"], a["registered_gate_minus_matched_random"]
            line = (
                f"{sid:9s} {arm:10s} n={a['exposed']:3d}  gate-rand {100 * g['estimate']:+5.2f} "
                f"[{100 * g['ci95'][0]:+.2f}, {100 * g['ci95'][1]:+.2f}]  "
                f"headroom {100 * d['headroom.oracle_minus_matched_random']:+5.2f}  "
                f"capture {d['capture']:.2f}  rescuable {100 * d['rescuable']:5.2f}"
            )
            if a["intervals"]:
                h = a["intervals"]["headroom.oracle_minus_matched_random"]["ci95"]
                c = a["intervals"]["capture"]["ci95"]
                line += f"  headroom CI [{100 * h[0]:+.2f}, {100 * h[1]:+.2f}]"
                line += f"  capture CI [{c[0]:.2f}, {c[1]:.2f}]"
            print(line)


if __name__ == "__main__":
    main()
