"""Render capstone figures and tables from the verified held-out metrics JSON."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from statistics import mean

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import MultipleLocator, PercentFormatter

MODELS = {
    "qwen15b": ("Qwen 1.5B", "#176B99", "-"),
    "llama3b": ("Llama 3B", "#AB4C22", "--"),
    "qwen7b": ("Qwen 7B", "#287758", "-."),
}
PANELS = {
    "official_reference_compliance": "Reference compliance",
    "tooleyes_relevance": "ToolEyes name relevance",
}
REFERENCE = "official_reference_compliance"
NAVY = "#172D49"
GRAY = "#4D5F73"
LIGHT = "#DDE5ED"
PURPLE = "#664A83"
STATIC_POLICIES = {
    "small_only": "Small only",
    "model_gate": "Model-specific gate",
    "matched_random": "Random at model-specific gate budget",
    "global_gate": "Shared gate",
    "global_matched_random": "Random at shared gate budget",
    "fallback_only": "Fallback only",
    "always_cascade": "Always escalate",
}
RECOVERY_POLICIES = (
    ("small_only", "Small only", "small_only_correct", "o"),
    ("gated", "Frozen gate", "gated_correct", "D"),
    ("always_fallback", "Always escalate", "always_fallback_correct", "s"),
)


def format_figure():
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "figure.facecolor": "white",
        "axes.labelcolor": NAVY,
        "axes.edgecolor": "#A9BACB",
        "axes.spines.right": False,
        "axes.spines.top": False,
        "xtick.color": GRAY,
        "ytick.color": GRAY,
        "text.color": NAVY,
        "pdf.fonttype": 42,
    })


def grid(axis, direction):
    axis.set_axisbelow(True)
    axis.grid(axis=direction, color=LIGHT, linewidth=0.75)
    axis.tick_params(length=0, pad=6)


def label_panel(axis, title):
    axis.set_title(title, loc="left", color=NAVY, fontsize=12, fontweight="bold", pad=12)


def risk_coverage(metrics):
    figure, axes = plt.subplots(1, 2, figsize=(10.8, 4.3), sharey=True)
    figure.subplots_adjust(left=0.091, right=0.975, top=0.79, bottom=0.22, wspace=0.16)
    figure.suptitle("Tool-call error rate as coverage increases", x=0.09, ha="left",
                    fontsize=16, fontweight="bold")
    for (panel, title), axis in zip(PANELS.items(), axes, strict=True):
        count = metrics["static"]["qwen15b"][panel]["rows"]
        label_panel(axis, f"{title}  ·  n = {count}")
        for model, (name, color, style) in MODELS.items():
            result = metrics["static"][model][panel]["uncertainty"]["risk_coverage"]
            points = result["points"][1:]
            coverage = [0, *(point["panel_coverage"] for point in points)]
            risk = [points[0]["risk"], *(point["risk"] for point in points)]
            axis.step(coverage, risk, where="pre", color=color, linestyle=style,
                      linewidth=1.9, label=name)
            axis.scatter(coverage[-1], risk[-1], s=20, color=color, zorder=4, clip_on=False)
        axis.set(xlim=(0, 1.015), ylim=(0, 1.02), xlabel="Share of all panel cases accepted")
        axis.xaxis.set_major_locator(MultipleLocator(0.25))
        axis.xaxis.set_major_formatter(PercentFormatter(1))
        axis.yaxis.set_major_locator(MultipleLocator(0.25))
        axis.yaxis.set_major_formatter(PercentFormatter(1))
        grid(axis, "both")
    axes[0].set_ylabel("Error rate among accepted cases")
    handles, labels = axes[0].get_legend_handles_labels()
    figure.legend(handles, labels, loc="lower center", bbox_to_anchor=(0.50, 0.01),
                  ncols=3, frameon=False, handlelength=3)
    return figure


def interval_mark(axis, y, point, bounds, color, marker="o"):
    low, high = bounds
    axis.hlines(y, 100 * low, 100 * high, color=color, linewidth=1.8, zorder=3)
    axis.vlines([100 * low, 100 * high], y - 0.06, y + 0.06,
                color=color, linewidth=1.2, zorder=3)
    axis.plot(100 * point, y, marker=marker, color=color, markersize=5.6,
              linestyle="none", zorder=4)


def static_intervals(metrics):
    figure, axes = plt.subplots(1, 2, figsize=(10.8, 4.3), sharey=True)
    figure.subplots_adjust(left=0.145, right=0.98, top=0.79, bottom=0.22, wspace=0.22)
    figure.suptitle("Static routing gains depend on the baseline", x=0.145, ha="left",
                    fontsize=16, fontweight="bold")
    for axis, comparator, title, limits in zip(
        axes, ("small", "random"), ("Versus small only", "Versus matched random"),
        ((-9, 25), (-7, 8)), strict=True,
    ):
        label_panel(axis, title)
        for index, model in enumerate(MODELS):
            intervals = metrics["static"][model][REFERENCE]["paired_intervals"]
            for key, style in (
                (f"gate_vs_{comparator}", (-0.145, "#176B99", "o")),
                (f"global_gate_vs_{comparator}", (0.145, PURPLE, "s")),
            ):
                shift, color, marker = style
                value = intervals[key]
                interval_mark(axis, index + shift, value["point"],
                              value["interval_95_percentile"], color, marker)
        axis.axvline(0, color=GRAY, linestyle="--", linewidth=1.1)
        axis.set(xlim=limits, ylim=(2.55, -0.55),
                 xlabel="Change in reference match rate (pp)")
        axis.set_yticks(range(len(MODELS)), [value[0] for value in MODELS.values()])
        grid(axis, "x")
    figure.legend(
        [Line2D([], [], marker="o", color="#176B99"), Line2D([], [], marker="s", color=PURPLE)],
        ["Model-specific gate", "Shared gate"], loc="lower center",
        bbox_to_anchor=(0.55, 0.01), ncols=2, frameon=False,
    )
    return figure


def recovery_tradeoff(metrics):
    figure, (time_axis, interval_axis) = plt.subplots(
        1, 2, figsize=(11.2, 4.6), gridspec_kw={"width_ratios": [1.28, 1]},
    )
    figure.subplots_adjust(left=0.085, right=0.97, top=0.80, bottom=0.26, wspace=0.45)
    figure.suptitle("Recovery trade-off after simulated tool faults", x=0.085, ha="left",
                    fontsize=16, fontweight="bold")
    label_panel(time_axis, "Reference matches and replayed time")
    label_panel(interval_axis, "Gate versus matched random")
    for index, (model, (_, color, style)) in enumerate(MODELS.items()):
        row = metrics["recovery"]["models"][model]["panels"][REFERENCE]
        times = [row["mean_episode_model_seconds"][key] for key, _, _, _ in RECOVERY_POLICIES]
        rates = [row[field] / row["episodes"] for _, _, field, _ in RECOVERY_POLICIES]
        time_axis.plot(times, rates, color=color, linestyle=style, linewidth=1.3)
        for elapsed, rate, (key, _, _, marker) in zip(times, rates, RECOVERY_POLICIES, strict=True):
            time_axis.plot(
                elapsed, rate, color=color, marker=marker, linestyle="none",
                markerfacecolor=color if key == "gated" else "white",
                markersize=6 if key == "gated" else 8, markeredgewidth=1.4,
            )
        interval = row["paired_intervals"]["gate_vs_random"]
        interval_mark(interval_axis, index, interval["point"], interval["interval_95_percentile"],
                      color, marker="D")
        interval_axis.text(
            0.98, index + 0.23, f"{interval['point'] * 100:+.2f} pp",
            transform=interval_axis.get_yaxis_transform(), ha="right", va="center",
            fontsize=8.4, color=color,
        )
    time_axis.set(xlim=(3, 14.25), ylim=(0, 0.56),
                  xlabel="Mean model-request time per episode (s)", ylabel="Reference match rate")
    time_axis.yaxis.set_major_locator(MultipleLocator(0.10))
    time_axis.yaxis.set_major_formatter(PercentFormatter(1))
    interval_axis.set(xlim=(-5.2, 6.2), ylim=(2.56, -0.56),
                      xlabel="Change in reference match rate (pp)")
    interval_axis.set_yticks(range(len(MODELS)), [value[0] for value in MODELS.values()])
    interval_axis.axvline(0, color=GRAY, linestyle="--", linewidth=1.1)
    for axis in (time_axis, interval_axis):
        grid(axis, "both" if axis is time_axis else "x")
    figure.legend(
        [Line2D([], [], color=color, linestyle=style) for _, color, style in MODELS.values()],
        [name for name, _, _ in MODELS.values()], loc="lower center",
        bbox_to_anchor=(0.53, 0.064), ncols=3, frameon=False,
    )
    figure.legend(
        [Line2D([], [], color=NAVY, linestyle="none", marker=marker,
                markerfacecolor=NAVY if key == "gated" else "white")
         for key, _, _, marker in RECOVERY_POLICIES],
        [name for _, name, _, _ in RECOVERY_POLICIES], loc="lower center",
        bbox_to_anchor=(0.53, 0.004), ncols=3, frameon=False,
    )
    return figure


def percent(value):
    return f"{100 * value:.1f}%"


def contrast(point, bounds):
    if bounds is None:
        return f"{point * 100:+.2f} [unavailable]"
    return f"{100 * point:+.2f} [{100 * bounds[0]:+.2f}, {100 * bounds[1]:+.2f}]"


def paired_contrast(value):
    return contrast(value["point"], value["interval_95_percentile"])


def policy_summary(policy):
    if isinstance(policy, dict):
        return policy
    return {key: mean(row[key] for row in policy) for key in policy[0]}


def table(headers, rows):
    names = "| " + " | ".join(headers) + " |"
    rule = "| " + " | ".join(["---"] * len(headers)) + " |"
    body = ["| " + " | ".join(str(value) for value in row) + " |" for row in rows]
    return "\n".join([names, rule, *body])


def tables(metrics):
    sections = [
        "# UQRoute-TC final result tables",
        "The two endpoints use separate denominators. Reference compliance checks agreement "
        "with a benchmark reference. ToolEyes checks tool-name relevance. Static match rates "
        "include the ten reference requests blocked during construction. Static fallback rates, "
        "token use, and time use the runnable population.",
        "## Table 1. Single-generation tool-call uncertainty",
        "Error is the positive class. NLL availability is reported against all cases in each "
        "perturbed panel. Area under the risk–coverage curve (AURC) uses the NLL-eligible "
        "cohort. Expected calibration error (ECE) uses ten equal-width bins. High confidence "
        "uses a frozen predicted-correctness threshold of 90%.",
    ]
    uncertainty_rows = []
    for panel, endpoint in PANELS.items():
        for model, (name, _, _) in MODELS.items():
            row = metrics["static"][model][panel]
            uq = row["uncertainty"]
            uncertainty_rows.append((
                endpoint, name, f"{uq['eligible_rows']}/{row['rows']}",
                percent(uq["error_prevalence"]), f"{uq['auroc']:.4f}",
                f"{uq['average_precision']:.4f}",
                f"{uq['risk_coverage']['tie_block_right_step_area_on_eligible_coverage']:.4f}",
                f"{uq['brier_score']:.4f}", f"{uq['ece_10_equal_width_bins']:.4f}",
                f"{uq['high_confidence_errors']}/{uq['high_confidence_rows']}",
            ))
    sections.append(table(
        ("Endpoint", "Model", "NLL available", "Error rate", "AUROC", "AP", "AURC", "Brier",
         "ECE", "Errors / high-confidence calls"), uncertainty_rows,
    ))
    sections.extend([
        "## Table 2. Static routing and resource use",
        "Random rows average ten frozen seeds. Fractional counts reflect that average. "
        "The shared gate uses a common calibrated cutoff within each endpoint. The development "
        "cap was 25%. The table reports the realized held-out fallback rates. Mean request "
        "time sums saved durations of calls made by each policy. Tokens per match use "
        "total input and output tokens divided by total matches.",
    ])
    for panel, endpoint in PANELS.items():
        sections.append(f"### {endpoint}")
        rows = []
        effects = []
        for model, (name, _, _) in MODELS.items():
            row = metrics["static"][model][panel]
            for key, label in STATIC_POLICIES.items():
                value = policy_summary(row[key])
                rows.append((
                    name, label, f"{value['correct']:g}/{row['rows']}",
                    percent(value["correct"] / row["rows"]),
                    f"{value['fallback_calls']:g}/{row['runnable']}",
                    percent(value["fallback_calls"] / row["runnable"]),
                    f"{value['mean_request_seconds']:.2f}",
                    f"{value['total_tokens'] / value['correct']:,.0f}",
                ))
            intervals = row["paired_intervals"]
            for key, label in (("gate", "Model-specific gate"), ("global_gate", "Shared gate")):
                effects.append((
                    name, label, paired_contrast(intervals[f"{key}_vs_small"]),
                    paired_contrast(intervals[f"{key}_vs_random"]),
                ))
        sections.append(table(
            ("Small model", "Policy", "Matches", "Match rate", "Fallback calls", "Fallback rate",
             "Mean seconds", "Tokens per match"), rows,
        ))
        sections.append(table(
            ("Small model", "Policy", "vs. small only, pp [95% CI]",
             "vs. matched random, pp [95% CI]"), effects,
        ))
    sections.extend([
        "## Table 3. Recovery after simulated faults",
        "Recovery uses injected episodes. The 42 candidates with no injected fault are excluded. "
        "Replayed episode time includes the initial and post-fault small-model calls, plus "
        "fallback when selected.",
    ])
    for panel, endpoint in PANELS.items():
        sections.append(f"### {endpoint}")
        rows = []
        for model, (name, _, _) in MODELS.items():
            row = metrics["recovery"]["models"][model]["panels"][panel]
            n = row["episodes"]
            times = row["mean_episode_model_seconds"]
            intervals = row["paired_intervals"]
            random_matches = mean(row["matched_random_correct"])
            rows.append((
                name, row["groups"], f"{row['small_only_correct']}/{n}",
                f"{row['gated_correct']}/{n}", f"{row['always_fallback_correct']}/{n}",
                f"{random_matches:g}/{n}", f"{row['gated_fallback_calls']}/{n}",
                " / ".join(f"{times[key]:.2f}" for key, _, _, _ in RECOVERY_POLICIES),
                contrast((row["gated_correct"] - row["small_only_correct"]) / n,
                         row["gated_minus_small_correctness_95pct_cluster_bootstrap"]),
                paired_contrast(intervals["gate_vs_always_cascade"]),
                paired_contrast(intervals["gate_vs_random"]),
            ))
        sections.append(table(
            ("Small model", "Base-task groups", "Small only", "Gate", "Always escalate",
             "Matched random", "Gate fallback calls", "Seconds, small / gate / always",
             "vs. small, pp [95% CI]", "vs. always, pp [95% CI]",
             "vs. random, pp [95% CI]"), rows,
        ))
    sections.append(
        "Intervals are paired and pointwise, using 2,000 bootstrap draws over canonical "
        "base-task groups within benchmark with seed 1729. The random baseline preserves "
        "mandatory fallback cases and the gate's total fallback-call count.",
    )
    return "\n\n".join(sections) + "\n"


def captions(metrics_name, digest):
    return f"""# UQRoute-TC figures and tables

The three figures are available as 300-dpi PNGs and vector PDFs. Use the PNGs in slides and
the PDFs in the report. The tables include both held-out endpoints and the paired intervals.

## Figure 1. Tool-call error rate as coverage increases

Cases with available whole-output mean token negative log-likelihood (NLL) enter from lowest
to highest NLL. Equal scores enter together. Coverage divides accepted cases by the full
perturbed panel size. Risk is the fraction of accepted cases that miss the reference or fail
the ToolEyes tool-name relevance check. Points mark the maximum coverage with available NLL.
At zero accepted cases the error rate is undefined.
[Related risk–coverage work by Ye et al.](https://arxiv.org/html/2604.22985v2)

## Figure 2. Static routing gains depend on the baseline

Changes in benchmark reference-match rate, with 95% paired intervals, over 589 perturbed
reference cases. The panel includes ten construction blocks. The left panel compares each
frozen gate to the standalone small model. The right panel compares each gate to random routing
with the same mandatory and total fallback referrals. The dashed lines mark a zero-point change.
The panels use different horizontal scales.

## Figure 3. Recovery trade-off after simulated tool faults

The left panel compares reference-match rate and mean replayed model-request time for
small-only recovery, gated recovery, and always escalating. The two Llama 3B policies that
always use fallback overlap. The right panel compares the gate with matched random routing
and shows 95% paired intervals. Qwen 1.5B uses 234 reference episodes. Llama 3B and Qwen 7B use
258 each. ToolEyes results appear in Table 3. Replayed model time excludes tool execution and
live orchestration. Recovery scores measure reference agreement under injected feedback.

## Reproduce the figures

- Input file `{metrics_name}`
- SHA-256 digest `{digest}`

From the repository, run:

```bash
python -m tools.held_out_evaluation_v1.render_results \\
  docs/evidence/held_out_summary_metrics_v1.json outputs/held_out_figures
```

Requires Python and Matplotlib.
[Matplotlib export documentation](https://matplotlib.org/stable/api/_as_gen/matplotlib.pyplot.savefig.html)
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metrics", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = args.metrics.read_bytes()
    metrics = json.loads(data)
    args.output.mkdir(parents=True, exist_ok=True)
    format_figure()
    for name, render in (
        ("01_uncertainty_risk_coverage", risk_coverage),
        ("02_static_routing_intervals", static_intervals),
        ("03_recovery_tradeoff", recovery_tradeoff),
    ):
        figure = render(metrics)
        figure.savefig(args.output / f"{name}.pdf", metadata={"CreationDate": None})
        figure.savefig(args.output / f"{name}.png", dpi=300)
        plt.close(figure)
    (args.output / "README.md").write_text(
        captions(args.metrics.name, sha256(data).hexdigest()), encoding="utf-8", newline="\n",
    )
    (args.output / "UQRoute_TC_Final_Tables.md").write_text(tables(metrics), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
