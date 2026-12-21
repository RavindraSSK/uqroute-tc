"""Reproduce the paper's numbers from a fresh clone, on CPU, with one command.

    python -m tools.reproduce

Sends no model request and needs no GPU. Steps:
  1. Verify every committed evidence checksum under docs/evidence.
  2. Fetch the pinned BFCL wheel from PyPI (bfcl-eval==2026.3.23) and check its SHA-256.
  3. Recompute the main held-out table from the committed per-episode rows: fault-macro success
     of every policy and the registered paired group-bootstrap intervals (2,000 draws, seed 42).
     Both must equal the committed held-out summaries.
  4. Re-run every secondary, exploratory and post-hoc analysis and require byte-identical output
     to the committed evidence.
  5. Write the main table to reproduced/main_table.md and print it.
Exit status 0 means every number in the paper's tables was reproduced.

Options: --skip-wheel skips the steps that need the BFCL wheel (cost, signal comparison, N1).
--anonymized-mirror tolerates checksum mismatches in evidence files that the reproduction does
not read (an anonymizing mirror rewrites identity terms inside a few of them).
"""

import argparse
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from tools.bfcl_recovery_v1 import run  # noqa: E402
from tools.bfcl_recovery_v1.experiment import development_intervals  # noqa: E402
from tools.bfcl_recovery_v1.simulator import RECOVERABLE, TERMINAL  # noqa: E402

EVIDENCE = ROOT / "docs/evidence"
WHEEL = ROOT / "inputs/amendment6/bfcl_eval-2026.3.23-py3-none-any.whl"
WHEEL_SPEC = "bfcl-eval==2026.3.23"
WHEEL_SHA = "3bb6dfa5f0c68ad403c9ec50b00db2bb3b4cc9b38ab1ff33f48fe30d853d3a0a"
BOOTSTRAP = {"draws": 2000, "seed": 42}
POLICIES = ("small", "fallback", "gate", "matched_random", "repair", "hybrid", "oracle")
MAIN = (("A", "original"), ("A", "structured"), ("B", "original"))
# Evidence the reproduction reads or compares against; everything else is only checksummed.
USED = (
    "amendment6/dev/",
    "amendment6/eval/",
    "amendment7/eval/",
    "amendment7/analysis.json",
    "n1/eval/",
    "n1/analysis.json",
    "exploratory/",
    "cost/",
    "n2/",
    "bfcl_evaluation_v1.json",
    "original/",
    "held_out_summary_metrics_v1.json",
)


def shown(path):
    """Repository-relative when inside the repository, else absolute (--out may be anywhere)."""
    path = Path(path).resolve()
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_sidecars(tolerate_unused):
    """Every committed sidecar must match. Returns (checked, tolerated) paths."""
    checked, tolerated = [], []
    for sidecar in sorted(EVIDENCE.rglob("*.sha256")):
        target = sidecar.with_suffix("")
        expected = f"{sha256(target)}  {target.name}\n".encode()
        if sidecar.read_bytes() == expected:
            checked.append(target)
        elif tolerate_unused and not target.relative_to(EVIDENCE).as_posix().startswith(USED):
            tolerated.append(target)
        else:
            raise SystemExit(f"Checksum mismatch: {target.relative_to(EVIDENCE).as_posix()}")
    return checked, tolerated


def fetch_wheel():
    if not WHEEL.is_file():
        WHEEL.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "download",
                WHEEL_SPEC,
                "--no-deps",
                "--only-binary",
                ":all:",
                "-d",
                str(WHEEL.parent),
                "-q",
            ],
            check=True,
        )
    if sha256(WHEEL) != WHEEL_SHA:
        raise SystemExit(f"BFCL wheel SHA-256 differs from the pinned {WHEEL_SHA}")
    return WHEEL


def main_table():
    """Fault-macro rates and registered intervals from the committed rows, checked against
    the committed summaries."""
    table = {}
    for pair in sorted({p for p, _ in MAIN}):
        folder = EVIDENCE / "amendment6/eval" / pair
        rows, summary = run.read(folder / "bfcl-rows.json"), run.read(folder / "bfcl-summary.json")
        arms = tuple(arm for p, arm in MAIN if p == pair)
        intervals = development_intervals(rows, BOOTSTRAP, arms)
        for arm in arms:
            exposed = [
                r for r in rows if r["arm"] == arm and r["exposed"] and r["fault"] != TERMINAL
            ]
            rates = {}
            for policy in POLICIES:
                per_fault = [
                    [float(r["policies"][policy]["success"]) for r in exposed if r["fault"] == f]
                    for f in RECOVERABLE
                ]
                rates[policy] = sum(sum(v) / len(v) for v in per_fault) / len(RECOVERABLE)
                saved = summary["fault_macro_rates"][arm][policy]["primary_successes"]
                if abs(rates[policy] - saved) > 1e-12:
                    raise SystemExit(
                        f"{pair}.{arm} {policy}: recomputed rate differs from the summary"
                    )
            for key, value in intervals.items():
                if key.startswith(f"{arm}:") and value != summary["paired_primary_intervals"][key]:
                    raise SystemExit(f"{pair} {key}: recomputed intervals differ from the summary")
            table[f"{pair}.BFCL.{arm}"] = {
                "exposed": len(exposed),
                "rates": rates,
                "gate_minus_random": intervals[f"{arm}:gate-matched_random"]["overall"],
                "hybrid_minus_gate": intervals[f"{arm}:hybrid-gate"]["overall"],
            }
    return table


def analyses(wheel):
    """(name, committed evidence, producer) for every analysis that is re-run byte for byte."""
    from tools.analysis_v1 import (
        a9_retry_edits,
        amendment7_analysis,
        amendment9_analysis,
        amendment10_analysis,
        amendment11_analysis,
        cost_analysis,
        cross_study,
        fault_breakdown,
        first_call,
        n2_risk_cutoff,
        power,
        price_sensitivity,
        rescuability,
        routing_frontier,
        signal_comparison,
        tmb_fault_only,
        within_fault_auroc,
    )
    from tools.modal_runner import n1_analysis

    items = [
        (
            "fault breakdown (exploratory)",
            "exploratory/fault_breakdown.json",
            fault_breakdown.analyse,
        ),
        ("token-price sensitivity", "cost/price_sensitivity.json", price_sensitivity.analyse),
        ("N2 risk-controlled cutoff (post-hoc)", "n2/risk_cutoff.json", n2_risk_cutoff.analyse),
        ("Amendment 7 (72B fallback)", "amendment7/analysis.json", amendment7_analysis.analyse),
        ("rescuability (exploratory)", "exploratory/rescuability.json", rescuability.analyse),
        ("cross-study headroom (exploratory)", "exploratory/cross_study.json", cross_study.analyse),
        ("minimum detectable effect (exploratory)", "exploratory/power.json", power.analyse),
        ("first-call split (exploratory)", "exploratory/first_call.json", first_call.analyse),
        ("Amendment 9 (changed-call fault)", "amendment9/analysis.json",
         amendment9_analysis.analyse),
        ("Amendment 9 retry edits (exploratory)", "exploratory/a9_retry_edits.json",
         a9_retry_edits.analyse),
        ("Amendment 10 (unstated interface change)", "amendment10/analysis.json",
         amendment10_analysis.analyse),
        ("Amendment 11 (re-planning fallback)", "amendment11/analysis.json",
         amendment11_analysis.analyse),
        ("ToolMisuseBench random by fault (exploratory)", "exploratory/tmb_fault_only.json",
         tmb_fault_only.analyse),
        ("ungrouped random, referral frontier, rescuable AUROC, penalty check, A11 split (exploratory)",
         "exploratory/routing_frontier.json", routing_frontier.analyse),
    ]
    if wheel is not None:
        items += [
            (
                "cost, latency, budget curve",
                "cost/cost_analysis.json",
                lambda: cost_analysis.analyse(wheel),
            ),
            (
                "N1 error-message ablation",
                "n1/analysis.json",
                lambda: n1_analysis.analyse(
                    n1_analysis.load(EVIDENCE / "amendment6/eval/A", EVIDENCE / "n1/eval", wheel)
                ),
            ),
            (
                "AUROC within each fault (exploratory)",
                "exploratory/within_fault_auroc.json",
                lambda: within_fault_auroc.analyse(wheel),
            ),
            (
                "signal comparison (exploratory)",
                "exploratory/signal_comparison.json",
                lambda: signal_comparison.analyse(wheel),
            ),
        ]
    return items


def percent(x):
    return f"{100 * x:.1f}"


def interval(d):
    lo, hi = d["interval"]
    return f"{100 * d['difference']:+.2f} [{100 * lo:+.2f}, {100 * hi:+.2f}]"


def toolmisuse():
    """ToolMisuseBench policy rates from the committed, checksummed summary. Re-scoring them needs
    the frozen ToolMisuseBench bundle, which is not redistributed here."""
    path = EVIDENCE / "amendment6/eval/A/toolmisusebench-summary.json"
    return run.read(path)["policies"]


def markdown(table, n1, tmb=None):
    head = ["Arm", "n", *POLICIES, "Gate − random (pp)", "Hybrid − gate (pp)"]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for name, t in table.items():
        lines.append(
            "| "
            + " | ".join(
                [
                    name,
                    str(t["exposed"]),
                    *(percent(t["rates"][p]) for p in POLICIES),
                    interval(t["gate_minus_random"]),
                    interval(t["hybrid_minus_gate"]),
                ]
            )
            + " |"
        )
    lines += [
        "",
        "Success rates are fault-macro % on the registered primary endpoint, held-out split.",
    ]
    if tmb:
        cells = ", ".join(
            f"{k} {percent(v['success_rate'])}% ({v['fallback_calls']} fallback calls)"
            for k, v in tmb.items()
        )
        lines += ["", f"ToolMisuseBench (Pair A, committed summary): {cells}."]
    if n1:
        c = n1["contrasts"]["stripped-original"]["gate_gain"]
        lo, hi = c["ci95"]
        lines += [
            "",
            f"N1 stripped − original gate gain: {100 * c['estimate']:+.2f} pp "
            f"[{100 * lo:+.2f}, {100 * hi:+.2f}]; decision: {n1['primary_decision']}.",
        ]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--skip-wheel", action="store_true")
    parser.add_argument("--anonymized-mirror", action="store_true")
    parser.add_argument("--out", type=Path, default=ROOT / "reproduced")
    args = parser.parse_args()

    checked, tolerated = check_sidecars(args.anonymized_mirror)
    print(
        f"[1/5] evidence checksums: {len(checked)} verified"
        + (f", {len(tolerated)} rewritten by the mirror and not used" if tolerated else "")
    )

    wheel = None if args.skip_wheel else fetch_wheel()
    print("[2/5] BFCL wheel: " + ("skipped" if wheel is None else f"{WHEEL_SPEC} SHA-256 verified"))

    table = main_table()
    print("[3/5] main held-out table: rates and intervals equal the committed summaries")

    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as scratch:
        for name, relative, produce in analyses(wheel):
            committed = EVIDENCE / relative
            fresh = Path(scratch) / committed.name
            run.write_evidence(fresh, produce())
            if fresh.read_bytes() != committed.read_bytes():
                raise SystemExit(
                    f"{name}: re-run output differs from {committed.relative_to(ROOT)}"
                )
            print(f"[4/5] {name}: identical to {committed.relative_to(ROOT)}")

    n1 = run.read(EVIDENCE / "n1/analysis.json") if wheel is not None else None
    text = markdown(table, n1, toolmisuse())
    (args.out / "main_table.md").write_text(text, encoding="utf-8", newline="\n")
    print(f"[5/5] wrote {shown(args.out / 'main_table.md')}\n")
    print(text)


if __name__ == "__main__":
    main()
