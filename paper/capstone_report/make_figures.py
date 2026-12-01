"""Render the capstone report figures from the committed evidence JSONs."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.ticker import MaxNLocator


REPORT_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = REPORT_DIR.parents[1] / "docs" / "evidence"
NAVY = "#172D49"
BLUE = "#176B99"
GRAY = "#526274"
GRID = "#DDE5ED"
POLICIES = (
    ("small", "7B retry", "#526274", "o"),
    ("fallback", "Always 14B", "#97603A", "s"),
    ("gate", "NLL gate", BLUE, "D"),
    ("matched_random", "Matched random", "#775491", "v"),
    ("repair", "Deterministic repair", "#287758", "^"),
    ("hybrid", "Live hybrid", "#AA3E60", "P"),
)


def read_evidence(filename):
    return json.loads((EVIDENCE_DIR / filename).read_text(encoding="utf-8"))


def to_percentage_points(estimate, point_key, interval_key, scale):
    low, high = estimate[interval_key]
    return estimate[point_key] * scale, low * scale, high * scale


def forest_plot(robustbench, toolmisuse, bfcl):
    qwen = robustbench["recovery"]["models"]["qwen7b"]["panels"]["official_reference_compliance"]
    tmb = toolmisuse["summary"]["arms"]["control"]
    bfcl_intervals = bfcl["paired_primary_intervals"]
    rows = [
        ("RobustBench-TC · Qwen 7B", to_percentage_points(
            qwen["paired_intervals"]["gate_vs_random"], "point", "interval_95_percentile", 100
        )),
        ("ToolMisuseBench · Original", to_percentage_points(
            tmb["gate_vs_matched_random"], "difference_pp", "ci95_pp", 1
        )),
        ("BFCL · Original", to_percentage_points(
            bfcl_intervals["original:gate-matched_random"]["overall"],
            "difference", "interval", 100
        )),
        ("BFCL · Structured", to_percentage_points(
            bfcl_intervals["structured:gate-matched_random"]["overall"],
            "difference", "interval", 100
        )),
    ]
    figure, axis = plt.subplots(figsize=(8.6, 3.1))
    figure.subplots_adjust(left=0.30, right=0.75, bottom=0.22, top=0.87)
    axis.set_axisbelow(True)
    axis.axvline(0, color=GRAY, linewidth=1, linestyle="--", zorder=1)
    for y, (_, (point, low, high)) in enumerate(rows):
        color = GRAY if low <= 0 <= high else BLUE
        axis.errorbar(
            point, y, xerr=[[point - low], [high - point]], fmt="o",
            color=color, capsize=4, linewidth=1.7, zorder=3,
        )
        annotation = f"{point:+.2f}  [{low:+.2f}, {high:+.2f}]".replace("-", "−")
        axis.text(1.06, y, annotation, transform=axis.get_yaxis_transform(),
                  va="center", color=NAVY)
    axis.text(1.06, 1.06, "Effect [95% CI]", transform=axis.transAxes,
              color=NAVY, fontweight="bold")
    axis.set_yticks(range(len(rows)), labels=[label for label, _ in rows])
    axis.set_ylim(len(rows) - 0.45, -0.55)
    axis.set_xlim(min(0, *(values[1] for _, values in rows)) - 0.45,
                  max(values[2] for _, values in rows) + 0.45)
    axis.set_xlabel("Gate − matched random (percentage points)")
    axis.xaxis.set_major_locator(MaxNLocator(nbins=6))
    axis.tick_params(axis="y", length=0, pad=9)
    axis.spines["left"].set_visible(False)
    axis.grid(axis="x", color=GRID, linewidth=0.7)
    return figure


def bfcl_scatter(bfcl):
    figure, axes = plt.subplots(1, 2, figsize=(8.6, 4.1), sharex=True, sharey=True)
    figure.subplots_adjust(left=0.10, right=0.98, bottom=0.24, top=0.89, wspace=0.12)
    for axis, arm in zip(axes, ("original", "structured")):
        totals = bfcl["per_arm_totals"][arm]
        for key, label, color, marker in POLICIES:
            policy = totals["policies"][key]
            axis.scatter(policy["fallback_calls"], policy["primary_successes"],
                         label=label, color=color, marker=marker, s=62,
                         edgecolor="white", linewidth=0.75, zorder=3)
        axis.set_title(f"{arm.capitalize()} prompt", loc="left", fontweight="bold")
        axis.margins(x=0.07, y=0.15)
        axis.grid(color=GRID, linewidth=0.7)
        axis.yaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))
        axis.xaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))
    axes[0].set_ylabel("Faulted-turn completions")
    figure.supxlabel("Fallback calls", y=0.13, fontsize=10, color=NAVY)
    handles, labels = axes[0].get_legend_handles_labels()
    figure.legend(handles, labels, loc="lower center", bbox_to_anchor=(0.5, 0.005),
                  ncols=3, frameon=False, fontsize=9)
    return figure


def save_figure(figure, output_dir, name):
    figure.savefig(output_dir / f"{name}.png", dpi=240)
    figure.savefig(output_dir / f"{name}.pdf", metadata={"CreationDate": None})
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=REPORT_DIR / "figures")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    plt.rcParams.update({
        "font.size": 10,
        "axes.edgecolor": GRID,
        "axes.labelcolor": NAVY,
        "axes.spines.right": False,
        "axes.spines.top": False,
        "text.color": NAVY,
        "xtick.color": GRAY,
        "ytick.color": GRAY,
        "pdf.fonttype": 42,
    })

    robustbench = read_evidence("held_out_summary_metrics_v1.json")
    toolmisuse = read_evidence("toolmisusebench_structured_feedback_v1.json")
    bfcl = read_evidence("bfcl_evaluation_v1.json")
    save_figure(forest_plot(robustbench, toolmisuse, bfcl), args.output_dir,
                "gate_vs_matched_random")
    save_figure(bfcl_scatter(bfcl), args.output_dir, "bfcl_policy_tradeoff")


if __name__ == "__main__":
    main()
