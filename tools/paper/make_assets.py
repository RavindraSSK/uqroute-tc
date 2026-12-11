"""Generate every number, table and figure in the paper from committed evidence (CPU).

Run from the repository root:  python -m tools.paper.make_assets
Writes paper/generated/*.tex and paper/figures/*.pdf. Each input file's SHA-256 sidecar is
verified first, and paper/generated/sources.tex lists the evidence hashes the paper used.
"""

import json
from pathlib import Path

from tools.modal_runner.dev_plan import verified_digest

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"
OUT = ROOT / "paper/generated"
FIGURES = ROOT / "paper/figures"

INPUTS = {
    "A": EVIDENCE / "amendment6/eval/A/bfcl-summary.json",
    "B": EVIDENCE / "amendment6/eval/B/bfcl-summary.json",
    "tmb": EVIDENCE / "amendment6/eval/A/toolmisusebench-summary.json",
    "n1": EVIDENCE / "n1/analysis.json",
    "cost": EVIDENCE / "cost/cost_analysis.json",
}
ARMS = (("A", "original", "A.BFCL.original", "Qwen3-8B $\\rightarrow$ 32B, original"),
        ("A", "structured", "A.BFCL.structured", "Qwen3-8B $\\rightarrow$ 32B, structured"),
        ("B", "original", "B.BFCL.original", "Llama-3.1-8B $\\rightarrow$ Gemma-3-27B"))
POLICIES = (("small", "Small only"), ("gate", "NLL gate"), ("matched_random", "Matched random"),
            ("fallback", "Always fallback"), ("repair", "Rule repair"), ("hybrid", "Repair + gate"))


def load():
    data = {}
    for key, path in INPUTS.items():
        verified_digest(path)
        data[key] = json.loads(path.read_text(encoding="utf-8"))
    return data


def pct(x, digits=1):
    return f"{100 * x:.{digits}f}"


def pp(estimate, ci, digits=2):
    lo, hi = ci
    return f"${100 * estimate:+.{digits}f}$ [{100 * lo:+.{digits}f}, {100 * hi:+.{digits}f}]"


def fallback_rates(summary, arm):
    faults = summary["by_arm_and_fault"][arm]
    rates = {}
    for policy, _ in POLICIES:
        rates[policy] = sum(v["policies"][policy]["fallback_calls"] / v["exposed"] for v in faults.values()) / len(faults)
    return rates


def main_table(data):
    head = " & ".join(["Policy"] + [label for *_, label in ARMS])
    lines = [r"\begin{tabular}{l" + "r" * len(ARMS) + "}", r"\toprule", head + r" \\", r"\midrule"]
    rates = {name: fallback_rates(data[pair], arm) for pair, arm, name, _ in ARMS}
    for policy, label in POLICIES:
        cells = []
        for pair, arm, name, _ in ARMS:
            success = data[pair]["fault_macro_rates"][arm][policy]["primary_successes"]
            cells.append(f"{pct(success)} ({pct(rates[name][policy], 0)})")
        lines.append(f"{label} & " + " & ".join(cells) + r" \\")
    exposed = [sum(v["exposed"] for v in data[pair]["by_arm_and_fault"][arm].values()) for pair, arm, *_ in ARMS]
    lines += [r"\midrule", "Exposed episodes & " + " & ".join(map(str, exposed)) + r" \\", r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines)


def contrast_table(data):
    rows = (("gate-matched_random", "Gate $-$ matched random"), ("gate-fallback", "Gate $-$ always fallback"),
            ("gate-repair", "Gate $-$ rule repair"), ("hybrid-gate", "Repair+gate $-$ gate"))
    lines = [r"\begin{tabular}{l" + "c" * len(ARMS) + "}", r"\toprule",
             " & ".join(["Contrast (pp)"] + [label for *_, label in ARMS]) + r" \\", r"\midrule"]
    for key, label in rows:
        cells = []
        for pair, arm, *_ in ARMS:
            value = data[pair]["paired_primary_intervals"][f"{arm}:{key}"]["overall"]
            cells.append(pp(value["difference"], value["interval"]))
        lines.append(f"{label} & " + " & ".join(cells) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines)


def n1_table(data):
    n1 = data["n1"]
    lines = [r"\begin{tabular}{lcc}", r"\toprule", r"Condition & Gate gain (pp) & AUROC \\", r"\midrule"]
    for condition, label in (("original", "Original error text"), ("structured", "Structured diagnostics"),
                             ("stripped", "Stripped (no error text)")):
        c = n1["conditions"][condition]
        auc = c["auroc"]
        lines.append(f"{label} & {pp(c['gate_gain']['estimate'], c['gate_gain']['ci95'])} & "
                     f"{auc['estimate']:.2f} [{auc['ci95'][0]:.2f}, {auc['ci95'][1]:.2f}]" + r" \\")
    lines.append(r"\midrule")
    for key, label in (("stripped-original", "Stripped $-$ original"), ("structured-original", "Structured $-$ original")):
        c = n1["contrasts"][key]
        auc = c["auroc"]
        lines.append(f"{label} & {pp(c['gate_gain']['estimate'], c['gate_gain']['ci95'])} & "
                     f"${auc['estimate']:+.2f}$ [{auc['ci95'][0]:+.2f}, {auc['ci95'][1]:+.2f}]" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines)


def cost_table(data):
    cost = data["cost"]["bfcl"]
    lines = [r"\begin{tabular}{lccc}", r"\toprule",
             r"Arm & Gain retained & Fallback calls & Recovery time vs.\ fallback \\", r"\midrule"]
    for pair, arm, name, label in ARMS:
        m = cost[name]["metrics"]
        keep, rel = m["gain_retention.gate"], m["relative_cost.gate_vs_fallback"]
        rate = m["gate.fallback_rate"]["estimate"]
        keep_text = (f"{pct(keep['estimate'], 0)}\\% [{pct(keep['ci95'][0], 0)}, {pct(keep['ci95'][1], 0)}]"
                     if keep["estimate"] is not None and keep["ci95"] and keep["ci95"][0] > 0
                     and m["gain.fallback_minus_small"]["ci95"][0] > 0 else "n/d")
        lines.append(f"{label} & {keep_text} & {pct(rate, 0)}\\% & "
                     f"{pct(rel['estimate'], 0)}\\% [{pct(rel['ci95'][0], 0)}, {pct(rel['ci95'][1], 0)}]" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines)


def macros(data):
    a = data["A"]["paired_primary_intervals"]
    b = data["B"]["paired_primary_intervals"]
    n1 = data["n1"]
    cost = data["cost"]["bfcl"]["A.BFCL.original"]["metrics"]
    tmb = data["tmb"]["policies"]

    def ci(value):
        return f"{100 * value['difference']:+.2f}~pp [{100 * value['interval'][0]:+.2f}, {100 * value['interval'][1]:+.2f}]"

    values = {
        "PrimaryEffect": ci(a["original:gate-matched_random"]["overall"]),
        "StructuredEffect": ci(a["structured:gate-matched_random"]["overall"]),
        "PairBEffect": ci(b["original:gate-matched_random"]["overall"]),
        "HybridGainA": ci(a["original:hybrid-gate"]["overall"]),
        "OriginalAUROC": f"{n1['conditions']['original']['auroc']['estimate']:.2f}",
        "StrippedAUROC": f"{n1['conditions']['stripped']['auroc']['estimate']:.2f}",
        "NOneEffect": (f"{100 * n1['contrasts']['stripped-original']['gate_gain']['estimate']:+.2f}~pp "
                       f"[{100 * n1['contrasts']['stripped-original']['gate_gain']['ci95'][0]:+.2f}, "
                       f"{100 * n1['contrasts']['stripped-original']['gate_gain']['ci95'][1]:+.2f}]"),
        "GainRetained": f"{100 * cost['gain_retention.gate']['estimate']:.0f}\\%",
        "GateFallbackRate": f"{100 * cost['gate.fallback_rate']['estimate']:.0f}\\%",
        "RelativeCost": f"{100 * cost['relative_cost.gate_vs_fallback']['estimate']:.0f}\\%",
        "TMBSuccess": f"{100 * tmb['gated']['success_rate']:.1f}\\%",
        "TMBGateCalls": str(tmb["gated"]["fallback_calls"]),
        "TMBAlwaysCalls": str(tmb["always_fallback"]["fallback_calls"]),
    }
    return "\n".join(f"\\newcommand{{\\{name}}}{{{text}}}" for name, text in values.items())


def budget_figure(data):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(7.0, 2.2), sharey=False)
    for ax, (pair, arm, name, label) in zip(axes, ARMS):
        curve = data["cost"]["bfcl"][name]["budget_curve"]
        x = [100 * p["fallback_rate"]["estimate"] for p in curve]
        gate = [100 * p["gate.success"]["estimate"] for p in curve]
        rand = [100 * p["matched_random.success"]["estimate"] for p in curve]
        ax.plot(x, gate, marker="o", markersize=3, linewidth=1.2, label="NLL gate", color="#1f4e79")
        ax.plot(x, rand, marker="s", markersize=3, linewidth=1.2, linestyle="--", label="Matched random", color="#a6a6a6")
        registered = [p for p in curve if p["registered"]][0]
        ax.scatter([100 * registered["fallback_rate"]["estimate"]], [100 * registered["gate.success"]["estimate"]],
                   s=30, facecolors="none", edgecolors="#c00000", zorder=5)
        ax.set_title(label.replace("$\\rightarrow$", "→"), fontsize=7)
        ax.set_xlabel("Fallback calls (%)", fontsize=7)
        ax.tick_params(labelsize=6)
        ax.grid(alpha=0.3, linewidth=0.5)
    axes[0].set_ylabel("Recovery success (%)", fontsize=7)
    axes[0].legend(fontsize=6, frameon=False)
    fig.tight_layout()
    FIGURES.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURES / "budget_curve.pdf", metadata={"CreationDate": None, "ModDate": None})
    plt.close(fig)


def main():
    data = load()
    OUT.mkdir(parents=True, exist_ok=True)
    outputs = {
        "main_table.tex": main_table(data), "contrast_table.tex": contrast_table(data),
        "n1_table.tex": n1_table(data), "cost_table.tex": cost_table(data), "numbers.tex": macros(data),
        "sources.tex": "\n".join(f"% {path.relative_to(ROOT).as_posix()} sha256={verified_digest(path)}"
                                 for path in INPUTS.values()),
    }
    for name, text in outputs.items():
        (OUT / name).write_text(text + "\n", encoding="utf-8", newline="\n")
    budget_figure(data)
    print("wrote", ", ".join(sorted(outputs)), "and figures/budget_curve.pdf")


if __name__ == "__main__":
    main()
