"""Generate every number, table and figure in the paper from committed evidence (CPU).

Run from the repository root:  PYTHONPATH=src:. python -m tools.paper.make_assets
Writes paper/generated/*.tex and paper/figures/*.pdf. Each input file's SHA-256 sidecar is
verified first, and paper/generated/sources.tex lists the evidence hashes the paper used.
"""

import json
import re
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
    "faults": EVIDENCE / "exploratory/fault_breakdown.json",
    "signals": EVIDENCE / "exploratory/signal_comparison.json",
    "price": EVIDENCE / "cost/price_sensitivity.json",
    "n2": EVIDENCE / "n2/risk_cutoff.json",
    "a7": EVIDENCE / "amendment7/analysis.json",
    "resc": EVIDENCE / "exploratory/rescuability.json",
    "cross": EVIDENCE / "exploratory/cross_study.json",
    "power": EVIDENCE / "exploratory/power.json",
    "first": EVIDENCE / "exploratory/first_call.json",
    "a9": EVIDENCE / "amendment9/analysis.json",
    "a9edits": EVIDENCE / "exploratory/a9_retry_edits.json",
    "a10": EVIDENCE / "amendment10/analysis.json",
    "a11": EVIDENCE / "amendment11/analysis.json",
    "wfauroc": EVIDENCE / "exploratory/within_fault_auroc.json",
    "tmbfault": EVIDENCE / "exploratory/tmb_fault_only.json",
    "frontier": EVIDENCE / "exploratory/routing_frontier.json",
}
# measured GPU request seconds of every held-out and development run (excludes warm-up and smoke tests)
GPU_BUDGETS = sorted(EVIDENCE.glob("**/gpu-budget.json"))
INPUTS |= {f"gpu:{path.relative_to(EVIDENCE).as_posix()}": path for path in GPU_BUDGETS}
FAULTS = (("schema_drift", "Schema drift"), ("rate_limit", "Rate limit"), ("timeout", "Timeout"),
          ("adversarial_error", "Adversarial"))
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


def auroc_ci(value):
    lo, hi = value["ci95"]
    return f"{value['estimate']:.2f} [{lo:.2f}, {hi:.2f}]"


def registered_reporting_table(data):
    lines = [r"\begin{tabular}{@{}lr@{}}", r"\toprule", r"Measure & Result \\", r"\midrule"]

    def heading(label):
        lines.append(r"\multicolumn{2}{@{}l}{\textbf{" + label + r"}} \\")

    def row(label, value):
        lines.append(f"{label} & {value}" + r" \\")

    heading("Pair B reachability (witness / exposed)")
    witness_counts = data["B"]["persistent_reachability_witness_counts"]
    for fault, label in FAULTS:
        counts = witness_counts[fault]
        row(label, f"{counts['reachable']} / {sum(counts.values())}")

    lines.append(r"\midrule")
    heading("Authorization (terminated / exposed / planned)")
    for pair in ("A", "B"):
        control = data[pair]["authorization_control"]
        row(f"Pair {pair}", f"{control['terminated_without_retry_or_change']} / "
            f"{control['exposed']} / {control['planned']}")

    lines.append(r"\midrule")
    heading("Repair + gate (tool attempts / model calls)")
    for pair, arm, *_ in ARMS:
        faults = data[pair]["by_arm_and_fault"][arm]
        hybrid = [fault["policies"]["hybrid"] for fault in faults.values()]
        attempts = sum(policy["tool_attempts"] for policy in hybrid)
        calls = sum(policy["small_retry_calls"] + policy["fallback_calls"] for policy in hybrid)
        row(f"Pair {pair}, {arm}", f"{attempts} / {calls}")

    lines.append(r"\midrule")
    heading("Descriptive failure-detection AUROC [95\\% CI]")
    row("Amendment 9", r"\AnineAUROC")
    row("Amendment 10", r"\AtenAUROC")
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines)


def contrast_table(data):
    rows = (("gate-matched_random", "Gate $-$ matched random"), ("gate-fallback", "Gate $-$ always fallback"),
            ("gate-repair", "Gate $-$ rule repair"), ("hybrid-gate", "Repair + gate $-$ gate"))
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


def fault_table(data):
    """Per-fault anatomy of the gate's referrals (exploratory) for the primary arm and Pair B."""
    arms = (("A.BFCL.original", "Pair A, original"), ("B.BFCL.original", "Pair B"))
    cols = ("small_failures", "rescuable", "rescued", "missed_rescuable")
    lines = [r"\begin{tabular}{l" + "rrrrc" * len(arms) + "}", r"\toprule",
             " & " + " & ".join(rf"\multicolumn{{5}}{{c}}{{{label}}}" for _, label in arms) + r" \\",
             " ".join(rf"\cmidrule(lr){{{2 + 5 * i}-{6 + 5 * i}}}" for i in range(len(arms))),
             "Fault & " + " & ".join(["Fail", "Resc.", "Got", "Miss", r"G$-$R"] * len(arms)) + r" \\", r"\midrule"]
    for key, label in FAULTS + (("total", "All"),):
        cells = []
        for name, _ in arms:
            arm = data["faults"]["arms"][name]
            anatomy = arm["anatomy_total"] if key == "total" else arm["per_fault"][key]["anatomy"]
            gain = arm["intervals"]["gate-matched_random"]["overall" if key == "total" else key]
            cells += [str(anatomy[c]) for c in cols] + [f"${100 * gain['difference']:+.1f}$"]
        if key == "total":
            lines.append(r"\midrule")
        lines.append(f"{label} & " + " & ".join(cells) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines)


def signal_table(data):
    arms = (("A.BFCL.original", "A, original"), ("A.BFCL.structured", "A, structured"),
            ("N1.A.BFCL.stripped", "A, stripped (N1)"), ("B.BFCL.original", "B, original"),
            ("A.ToolMisuseBench.original", "A, ToolMisuseBench"))
    signals = (("mean_nll", "Mean NLL"), ("max_surprisal", "Max NLL"), ("sequence_nll", "Sum NLL"),
               ("mean_entropy", "Entropy"), ("length", "Length"))
    lines = [r"\begin{tabular}{lr" + "c" * len(signals) + "}", r"\toprule",
             "Arm & $n$ & " + " & ".join(label for _, label in signals) + r" \\", r"\midrule"]
    for name, label in arms:
        arm = data["signals"]["arms"][name]
        cells = [f"{arm['auroc'][key]['estimate']:.2f}" for key, _ in signals]
        lines.append(f"{label} & {arm['scored_retries']} ({arm['failures']}) & " + " & ".join(cells) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines)


def n2_table(data):
    arm = data["n2"]["arms"]["A.BFCL.original"]
    rows = [("Registered 25\\% rule", arm["registered_25pct"])]
    rows += [(rf"$\alpha={float(a):.2f}$", v) for a, v in arm["alphas"].items()]
    lines = [r"\begin{tabular}{lcccc}", r"\toprule",
             r"Cutoff & Referred & Silent failures & Success & G$-$R (pp) \\", r"\midrule"]
    for label, v in rows:
        if "held_out" not in v:
            lines.append(f"{label} & \\multicolumn{{4}}{{c}}{{not certifiable}}" + r" \\")
            continue
        h = v["held_out"]
        risk, gain = h["silent_failure_risk"], h["gate_minus_random"]
        lines.append(f"{label} & {pct(h['referral_rate']['estimate'], 0)}\\% & "
                     f"{pct(risk['estimate'])}\\% [{pct(risk['ci95'][0])}, {pct(risk['ci95'][1])}] & "
                     f"{pct(h['gate.success']['estimate'])} & ${100 * gain['estimate']:+.2f}$" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines)


def ci(stat):
    lo, hi = stat["ci95"]
    return f"${100 * stat['estimate']:+.2f}$ [{100 * lo:+.2f}, {100 * hi:+.2f}]"


def a7_table(data):
    """Amendment 7: the same small model and gate with a 32B and a 72B fallback (primary arm)."""
    arm = data["a7"]["arms"]["original"]
    m, n = arm["metrics"], arm["rescuable_counts"]
    rows = [("Always fallback", "fallback"), ("NLL gate", "gate"), ("Matched random", "matched_random"),
            ("Repair + gate", "hybrid")]
    lines = [r"\begin{tabular}{lccc}", r"\toprule",
             r"Primary arm & Qwen3-32B & Qwen2.5-72B & $\Delta$ (pp) \\", r"\midrule"]
    for label, key in rows:
        a, c = m[f"{key}.A"]["estimate"], m[f"{key}.C"]["estimate"]
        diff = ci(m["manipulation.fallback_C_minus_A"]) if key == "fallback" else "--"
        lines.append(f"{label} & {pct(a)} & {pct(c)} & {diff}" + r" \\")
    lines.append(f"G$-$R (pp) & {ci(m['gate_minus_random.A'])} & {ci(m['gate_minus_random.C'])} & "
                 f"{ci(m['H7b.gain_C_minus_A'])}" + r" \\")
    lines.append(r"\midrule")
    lines.append(f"Rescuable failures (of {sum(n['small_failures'].values())}) & {sum(n['A'].values())} & "
                 f"{sum(n['C'].values())} & --" + r" \\")
    lines.append(f"\\quad on rate limit + timeout & {n['A']['rate_limit'] + n['A']['timeout']} & "
                 f"{n['C']['rate_limit'] + n['C']['timeout']} & --" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines)


def holm_macros(data, a, b, m7):
    """Post hoc Holm correction over the nine registered secondary tests (Table 9), two-sided alpha 0.05.

    Normal approximation: each test's standard error is its 95% bootstrap interval width / (2 * 1.96).
    The primary, N1 and amendment-primary tests are not in the family.
    """
    from math import erf, sqrt

    def as_stat(value):
        if "difference" in value:
            return value["difference"], value["interval"]
        return value["estimate"], value["ci95"]

    family = {
        "Pair A structured": as_stat(a["structured:gate-matched_random"]["overall"]),
        "Pair B": as_stat(b["original:gate-matched_random"]["overall"]),
        "ToolMisuseBench": (0.0, (0.0, 0.0)),  # gate and matched random identical: no test statistic
        "H7a": as_stat(m7["H7a.rescuable_C_minus_A"]),
        "H7b": as_stat(m7["H7b.gain_C_minus_A"]),
        "Pair C": as_stat(m7["gate_minus_random.C"]),
        "H9b": as_stat(data["a9"]["metrics"]["all.gate_minus_random"]),
        "H10b": as_stat(data["a10"]["metrics"]["all.gate_minus_random"]),
        "H11b": as_stat(data["a11"]["metrics"]["all.gate_minus_random"]),
    }
    pvalues = {}
    for name, (estimate, (lo, hi)) in family.items():
        se = (hi - lo) / (2 * 1.959964)
        if se == 0:
            pvalues[name] = 1.0
            continue
        z = abs(estimate) / se
        pvalues[name] = 2 * (1 - 0.5 * (1 + erf(z / sqrt(2))))
    survivors, m = [], len(pvalues)
    for rank, (name, p) in enumerate(sorted(pvalues.items(), key=lambda item: item[1])):
        if p > 0.05 / (m - rank):
            break
        survivors.append(name)
    return {"HolmFamily": str(m), "HolmSurvivors": ", ".join(survivors) if survivors else "none",
            "HolmCount": str(len(survivors))}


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
        "TMBSmallSuccess": f"{pct(tmb['small_retry']['success_rate'])}\\%",
        "TMBSuccess": f"{100 * tmb['gated']['success_rate']:.1f}\\%",
        "TMBGateCalls": str(tmb["gated"]["fallback_calls"]),
        "TMBAlwaysCalls": str(tmb["always_fallback"]["fallback_calls"]),
    }
    faults = data["faults"]["arms"]["A.BFCL.original"]
    total, adversarial = faults["anatomy_total"], faults["per_fault"]["adversarial_error"]["anatomy"]
    transient = [faults["per_fault"][f]["anatomy"] for f in ("rate_limit", "timeout")]
    double = sum(a["small_failures"] - a["rescuable"] for a in transient)
    repeats = sum(a["both_fail_fallback_repeats_initial"] for a in transient)
    values |= {
        "SmallFailures": str(total["small_failures"]), "Rescuable": str(total["rescuable"]),
        "AdvRescuable": str(adversarial["rescuable"]), "AdvRescued": str(adversarial["rescued"]),
        "RescuedTotal": str(total["rescued"]), "InVain": str(total["referred_in_vain"]),
        "GateReferrals": str(total["referred"]),
        "GateRefPassed": str(total["referred"] - total["referred_small_failed"]),
        "GateMissedFailures": str(total["small_failures"] - total["referred_small_failed"]),
        "GateAdvRate": f"{100 * adversarial['referred'] / adversarial['exposed']:.0f}\\%",
        "TransientDouble": str(double), "TransientRepeats": str(repeats),
        "SmallToFallbackTime": f"{cost['fallback.seconds']['estimate'] / cost['small.seconds']['estimate']:.2f}",
    }
    signals = data["signals"]["arms"]
    values["PairBAUROC"] = f"{signals['B.BFCL.original']['auroc']['mean_nll']['estimate']:.2f}"
    pair_b = signals["B.BFCL.original"]
    values["PairBScored"] = str(pair_b["scored_retries"])
    values["PairBPasses"] = str(pair_b["scored_retries"] - pair_b["failures"])
    values["TMBAUROC"] = f"{signals['A.ToolMisuseBench.original']['auroc']['mean_nll']['estimate']:.2f}"
    values["LengthAUROC"] = f"{signals['A.BFCL.original']['auroc']['length']['estimate']:.2f}"
    price = data["price"]["bfcl"]
    for pair, name in (("A", "A.BFCL.original"), ("B", "B.BFCL.original")):
        m = price[name]["metrics"]
        values[f"PriceRatio{pair}"] = f"{m['relative_cost.gate_vs_fallback']['estimate']:.2f}"
        values[f"BreakEven{pair}"] = f"{m['break_even_small_to_fallback_price_ratio']['estimate']:.2f}"
    values["PromptShare"] = f"{100 * price['A.BFCL.original']['metrics']['prompt_token_share']['estimate']:.0f}\\%"
    values["PriceDate"] = data["price"]["prices"]["fetched"]
    n2 = data["n2"]["arms"]["A.BFCL.original"]
    reg = n2["registered_25pct"]["held_out"]["silent_failure_risk"]
    values["RegisteredSilent"] = f"{pct(reg['estimate'])}\\%"
    values["PairBRegisteredSilent"] = (
        f"{pct(data['n2']['arms']['B.BFCL.original']['registered_25pct']['held_out']['silent_failure_risk']['estimate'])}\\%")
    twenty = n2["alphas"]["0.2"]["held_out"]
    values["NTwoReferral"] = f"{pct(twenty['referral_rate']['estimate'], 0)}\\%"
    values["NTwoSilent"] = f"{pct(twenty['silent_failure_risk']['estimate'])}\\%"
    values["DevGroups"] = str(n2["development_groups"])
    rates = data["A"]["fault_macro_rates"]["original"]
    ceiling = rates["oracle"]["primary_successes"] - rates["matched_random"]["primary_successes"]
    values["OracleGap"] = f"{100 * ceiling:.1f}~pp"
    values["CeilingShare"] = f"{100 * a['original:gate-matched_random']['overall']['difference'] / ceiling:.0f}\\%"
    for policy, name in (("small", "Small"), ("gate", "Gate"), ("fallback", "Fallback"), ("hybrid", "Hybrid")):
        values[f"FullConv{name}"] = f"{pct(rates[policy]['full_conversation_successes'])}\\%"
    a7 = data["a7"]["arms"]["original"]
    m7, n7 = a7["metrics"], a7["rescuable_counts"]
    fmt = lambda stat: f"{100 * stat['estimate']:+.2f}~pp [{100 * stat['ci95'][0]:+.2f}, {100 * stat['ci95'][1]:+.2f}]"  # noqa: E731
    values |= {
        "ManipEffect": fmt(m7["manipulation.fallback_C_minus_A"]),
        "HSevenA": fmt(m7["H7a.rescuable_C_minus_A"]), "HSevenB": fmt(m7["H7b.gain_C_minus_A"]),
        "CGain": fmt(m7["gate_minus_random.C"]),
        "TransientC": str(n7["C"]["rate_limit"] + n7["C"]["timeout"]),
        "TransientFailures": str(n7["small_failures"]["rate_limit"] + n7["small_failures"]["timeout"]),
        "RescuableC": str(sum(n7["C"].values())),
        "FallbackC": f"{pct(m7['fallback.C']['estimate'])}\\%", "GateC": f"{pct(m7['gate.C']['estimate'])}\\%",
    }
    for pair, name in (("A", "A"), ("C", "C")):
        r = data["resc"]["pairs"][pair]
        values[f"RepeatRef{name}"] = f"{pct(r['metrics']['repeat_rule.referral']['estimate'], 0)}\\%"
        values[f"RepeatDelta{name}"] = fmt(r["metrics"]["repeat_rule_minus_gate.success"])
        values[f"CellDelta{name}"] = fmt(r["metrics"]["cell_rule_minus_gate.success"])
        values[f"CellRef{name}"] = f"{pct(r['metrics']['cell_rule.referral']['estimate'], 0)}\\%"
        rep = r["cells"]["adversarial_error|repeats"]
        values[f"AdvRepeatRescued{name}"] = f"{rep['rescued']} of {rep['referred']}"
        chg = r["cells"]["adversarial_error|changes"]
        values[f"AdvChangeRescued{name}"] = f"{chg['rescued']} of {chg['referred']}"
    values["GateRef"] = f"{pct(data['resc']['pairs']['A']['metrics']['gate.referral']['estimate'], 0)}\\%"
    cross = data["cross"]["studies"]
    power = data["power"]["studies"]

    def head(study, arm="original"):
        return f"{100 * cross[study]['arms'][arm]['derived']['headroom.oracle_minus_matched_random']:.1f}"

    earlier = cross["original"]["arms"]["original"]["registered_gate_minus_matched_random"]
    a_rows = data["A"]["by_arm_and_fault"]["original"]

    def total(policy, key):
        return sum(v["policies"][policy][key] or 0 for v in a_rows.values())

    first = data["first"]["arms"]

    def pp(v):
        lo, hi = v["ci95"]
        if lo == hi == v["estimate"]:
            # no event in any resample: the percentile interval is a single point, so report none
            return f"{100 * v['estimate']:+.2f}~pp (no events; no interval)"
        return f"{100 * v['estimate']:+.2f}~pp [{100 * lo:+.2f}, {100 * hi:+.2f}]"

    def head_ci(study, arm="original"):
        intervals = cross[study]["arms"][arm]["intervals"]
        lo, hi = intervals["headroom.oracle_minus_matched_random"]["ci95"]
        return f"{head(study, arm)} [{100 * lo:.1f}, {100 * hi:.1f}]"

    for name, key in (("A", "A.original"), ("Orig", "original.original"), ("C", "C.original")):
        c, m = first[key]["counts"], first[key]["intervals"]
        wrong = c["episodes"] - c["correct_first"]
        values |= {
            f"FCCorrect{name}": f"{c['correct_first']} of {c['episodes']}",
            f"FCKept{name}": str(c["correct_first_kept_by_small"]),
            f"FCRestored{name}": str(c["correct_first_restored_by_fallback"]),
            f"FCWrongFixed{name}": f"{c['wrong_first_fixed_by_fallback']} of {wrong}",
            f"FCGateRand{name}": pp(m["correct.gate_minus_random"]),
            f"FCRuleGate{name}": pp(m["fault_rule_minus_gate"]),
        }
    values |= {"HeadroomCIA": head_ci("A"), "HeadroomCIEarlier": head_ci("original")}
    tmb = data["tmbfault"]["pairs"]["A"]
    values |= {
        "TMBRandomFault": f"{100 * tmb['matched_random_fault_only']:.1f}\\%",
        "TMBRescuable": str(tmb["rescuable"]),
    }
    a9, edits = data["a9"], data["a9edits"]["roles"]
    m9, c9 = a9["metrics"], a9["counts"]
    values |= {
        "AnineExposed": str(c9["exposed"]),
        "AnineCorrect": str(c9["correct_first"]["episodes"]),
        "AnineWrong": str(c9["wrong_first"]["episodes"]),
        "AnineSuccess": f"{100 * m9['all.small']['estimate']:.1f}\\%",
        "AnineRescuable": f"{c9['correct_first']['rescuable'] + c9['wrong_first']['rescuable']}",
        "AnineHa": pp(m9["H9a.rescuable_A9_minus_A"]),
        "AnineGateRand": pp(m9["all.gate_minus_random"]),
        "AnineAUROC": auroc_ci(m9["all.auroc"]),
        "AnineHybridWrong": f"{c9['wrong_first']['hybrid']} of {c9['wrong_first']['episodes']}",
        "AnineRenamed": f"{edits['fallback']['renamed']} of {edits['fallback']['episodes']}",
        "AnineKeptFallback": f"{edits['fallback']['rest_unchanged']} of {edits['fallback']['episodes']}",
        "AnineKeptSmall": f"{edits['small']['rest_unchanged']} of {edits['small']['episodes']}",
    }
    a10 = data["a10"]
    m10, c10, e10 = a10["metrics"], a10["counts"], a10["retry_edits"]
    values |= {
        "AtenCorrect": str(c10["correct_first"]["episodes"]),
        "AtenWrong": str(c10["wrong_first"]["episodes"]),
        "AtenCorrectSmall": str(c10["correct_first"]["small"]),
        "AtenFallback": str(c10["correct_first"]["fallback"] + c10["wrong_first"]["fallback"]),
        "AtenRescuable": str(c10["correct_first"]["rescuable"] + c10["wrong_first"]["rescuable"]),
        "AtenHa": pp(m10["H10a.rescuable_A10_minus_A9"]),
        "AtenGateRand": pp(m10["all.gate_minus_random"]),
        "AtenAUROC": auroc_ci(m10["all.auroc"]),
        "AtenHybridWrong": f"{c10['wrong_first']['hybrid']} of {c10['wrong_first']['episodes']}",
        "AtenRenamedSmall": f"{e10['small']['renamed']} of {e10['small']['episodes']}",
        "AtenRenamedFallback": f"{e10['fallback']['renamed']} of {e10['fallback']['episodes']}",
    }
    a11 = data["a11"]
    m11, c11, r11 = a11["metrics"], a11["counts"], a11["replan_cases"]
    cf, wf11 = c11["correct_first"], c11["wrong_first"]
    values |= {
        "ElevenHa": pp(m11["H11a.rescuable_replan_minus_history"]),
        "ElevenGateRand": pp(m11["all.gate_minus_random"]),
        "ElevenRescuable": str(cf["rescuable"] + wf11["rescuable"]),
        "ElevenHistRescuable": str(cf["hist_rescuable"] + wf11["hist_rescuable"]),
        # fallback successes on wrong first calls, as \FCWrongFixedA counts them
        "ElevenWrongFixed": f"{wf11['fallback']} of {wf11['episodes']}",
        "ElevenWrongFixedHist": f"{wf11['hist_fallback']} of {wf11['episodes']}",
        "ElevenCorrectFallback": f"{cf['fallback']} of {cf['episodes']}",
        "ElevenCorrectFallbackHist": f"{cf['hist_fallback']} of {cf['episodes']}",
        "ElevenRestored": str(cf["rescuable"]),
        "ElevenRestoredHist": str(cf["hist_rescuable"]),
        "ElevenReplanCorrect": f"{r11['succeeds']} of {r11['cases']}",
        "ElevenSmallCorrect": f"{cf['episodes'] // len(c11['by_fault'])} of {r11['cases']}",
        "ElevenGate": f"{100 * m11['all.gate']['estimate']:.1f}\\%",
        "ElevenFallback": f"{100 * m11['all.fallback']['estimate']:.1f}\\%",
        "ElevenHeadroom": f"{100 * m11['all.oracle_minus_random']['estimate']:.1f}",
        "ElevenCapture": f"{100 * m11['all.capture']['estimate']:.0f}\\%",
        "ElevenCaptureCI": f"[{100 * m11['all.capture']['ci95'][0]:.0f}, {100 * m11['all.capture']['ci95'][1]:.0f}]",
        # rescues (fallback succeeds where the small retry fails) among wrong first calls, history fallback
        "WrongRescuedA": str(wf11["hist_rescuable"]),
        "ElevenCorrectGain": pp(m11["correct_first.gate_minus_random"]),
    }
    wf = data["wfauroc"]["arms"]
    strat = wf["A.BFCL.original"]["auroc"]["stratified"]
    values |= {
        "StratAUROC": f"{strat['estimate']:.2f} [{strat['ci95'][0]:.2f}, {strat['ci95'][1]:.2f}]",
        "StratAUROCB": f"{wf['B.BFCL.original']['auroc']['stratified']['estimate']:.2f}",
        "CStructEffect": pp(cross["C"]["arms"]["structured"]["registered_gate_minus_matched_random"]),
    }
    capture = cross["A"]["arms"]["original"]["intervals"]["capture"]
    lo, hi = capture["ci95"]
    values["CaptureCIA"] = f"{100 * capture['estimate']:.0f}\\% [{100 * lo:.0f}, {100 * hi:.0f}]"
    values |= {
        "EarlierGain": f"{100 * earlier['estimate']:+.2f}~pp [{100 * earlier['ci95'][0]:+.2f}, "
                       f"{100 * earlier['ci95'][1]:+.2f}]",
        "EarlierHeadroom": head("original"), "HeadroomA": head("A"), "HeadroomC": head("C"),
        "HeadroomB": head("B"),
        "MDEA": f"{100 * power['A']['original:gate-matched_random']['mde80']:.2f}",
        "MDEEarlier": f"{100 * power['original']['original:gate-matched_random']['mde80']:.2f}",
        "GateCallsA": str(total("gate", "small_retry_calls") + total("gate", "fallback_calls")),
        "HybridCallsA": str(total("hybrid", "small_retry_calls") + total("hybrid", "fallback_calls")),
        "GateToolA": str(total("gate", "tool_attempts")),
        "HybridToolA": str(total("hybrid", "tool_attempts")),
    }
    # short forms of numbers the introduction quotes in prose
    primary = a["original:gate-matched_random"]["overall"]
    values |= {
        "PrimaryUpper": f"{100 * primary['interval'][1]:.1f}",
        "CGainShort": f"{100 * m7['gate_minus_random.C']['estimate']:+.1f}",
        "PairBShort": f"{100 * b['original:gate-matched_random']['overall']['difference']:+.1f}",
    }
    # each held-out case is exposed under every fault, so episode counts are case counts times the faults
    fc = first["A.original"]["counts"]
    per_case = fc["episodes"] // len(FAULTS)
    assert per_case * len(FAULTS) == fc["episodes"]
    pair_b_cases = data["B"]["by_arm_and_fault"]["original"]["schema_drift"]["exposed"]
    values |= {"PanelCasesA": str(per_case),
               "PanelCasesB": str(pair_b_cases),
               "AdvHarmsA": str(data["faults"]["arms"]["A.BFCL.original"]["per_fault"]
                                ["adversarial_error"]["anatomy"]["referral_broke_success"]),
               "WrongFirstCasesA": str((fc["episodes"] - fc["correct_first"]) // len(FAULTS))}
    gpu = sum(data[key]["cumulative_gpu_seconds"] for key in data if key.startswith("gpu:"))
    values["TotalGPUHours"] = f"{gpu / 3600:.1f}"
    values |= holm_macros(data, a, b, m7)
    values["EarlierStructEffect"] = pp(cross["original"]["arms"]["structured"]["registered_gate_minus_matched_random"])
    rates_a = data["A"]["fault_macro_rates"]["original"]
    for name, policy in (("RepairRateA", "repair"), ("FallbackRateA", "fallback"), ("GateRateA", "gate")):
        values[name] = f"{pct(rates_a[policy]['primary_successes'])}\\%"
    fr = data["frontier"]
    u, det = fr["ungrouped_random"], fr["detection"]
    lo, hi = u["gate_minus_ungrouped_ci95"]
    values["GateUngroupedPoint"] = f"{100 * u['gate_minus_ungrouped']:+.2f}~pp"
    values["GateUngrouped"] = f"{100 * u['gate_minus_ungrouped']:+.2f}~pp [{100 * lo:+.2f}, {100 * hi:+.2f}]"
    for name, key in (
        ("AUROCRescPassed", "rescuable_vs_passed"),
        ("AUROCRescUnresc", "rescuable_vs_unrescuable"),
        ("AUROCRescUnrescStrat", "rescuable_vs_unrescuable_within_fault"),
    ):
        lo, hi = det[f"{key}_ci95"]
        values[name] = f"{det[key]:.2f} [{lo:.2f}, {hi:.2f}]"
    rt = fr["rescue_targeting"]
    values["RescuableAll"] = str(rt["rescuable"])
    values["GateRescueRefs"] = str(rt["gate_referred"])
    values["RandomRescueRefs"] = f"{rt['matched_random_expected']:.1f}"
    oa = fr["off_argmax"]
    values["OffArgmaxSmall"] = f"{oa['small']['off_argmax']} of {oa['small']['retries']}"
    values["OffArgmaxFallback"] = f"{oa['fallback']['off_argmax']} of {oa['fallback']['retries']}"
    values["OffArgmaxSmallFailed"] = str(oa["small"]["off_argmax_failed"])
    sp = fr["replan_split"]
    values["ElevenRescueShare"] = f"{100 * sp['rescue'] / sp['total']:.0f}\\%"
    values["ElevenHarmShare"] = f"{100 * sp['harm_avoidance'] / sp['total']:.0f}\\%"
    pb = signals["B.BFCL.original"]["auroc"]["mean_nll"]
    values["PairBAUROCCI"] = f"{pb['estimate']:.2f} [{pb['ci95'][0]:.2f}, {pb['ci95'][1]:.2f}]"
    grid = {round(100 * g["referral"]): g for g in fr["frontier"]["grid"]}
    values["OracleTenPct"] = f"{100 * grid[10]['oracle']:.1f}\\%"
    values["NLLTenPct"] = f"{100 * grid[10]['nll_rank']:.1f}\\%"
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


def headroom_figure(data):
    """Failed small retries per fault, and how many each fallback could rescue."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    n = data["a7"]["arms"]["original"]["rescuable_counts"]
    got = data["faults"]["arms"]["A.BFCL.original"]["per_fault"]
    faults = [key for key, _ in FAULTS]
    labels = [label for _, label in FAULTS]
    x = list(range(len(faults)))
    width = 0.2
    series = [("Small retry failed", [n["small_failures"][f] for f in faults], "#d9d9d9"),
              ("32B could rescue", [n["A"][f] for f in faults], "#1f4e79"),
              ("Gate rescued (32B)", [got[f]["anatomy"]["rescued"] for f in faults], "#9dc3e6"),
              ("72B could rescue", [n["C"][f] for f in faults], "#c55a11")]
    fig, ax = plt.subplots(figsize=(3.3, 2.0))
    for i, (label, values, color) in enumerate(series):
        ax.bar([v + (i - 1.5) * width for v in x], values, width, label=label, color=color)
    ax.set_xticks(x, labels, fontsize=6)
    ax.set_ylabel("Episodes", fontsize=7)
    ax.tick_params(labelsize=6)
    ax.legend(fontsize=5.5, frameon=False, loc="upper left")
    ax.grid(axis="y", alpha=0.3, linewidth=0.5)
    fig.tight_layout()
    fig.savefig(FIGURES / "headroom.pdf", metadata={"CreationDate": None, "ModDate": None})
    plt.close(fig)


# Figure 1 rows: (study key, arm, label, primary?). The earlier study is set apart (different
# model generation, same 78 cases); Pair B is the persistent-fault stress case.
FIG1_ROWS = (("original", "original", "Earlier: 7B $\\to$ 14B", False),
             ("A", "original", "A: 8B $\\to$ 32B", True),
             ("A", "structured", "A, structured", False),
             ("C", "original", "C: 8B $\\to$ 72B", False),
             ("C", "structured", "C, structured", False),
             ("A9", "original", "A, changed call", False),
             ("A10", "original", "A, unstated change", False),
             ("A11", "original", "A, re-planning fallback", False),
             ("B", "original", "B: Llama $\\to$ Gemma", False))
FOCAL, LIGHT, GREY, ALARM, CEILING = "#1f4e79", "#9dc3e6", "#d9d9d9", "#c55a11", "#eadfcd"


def detection_rescue_figure(data):
    """Figure 1: gate gain against perfect-router headroom (a); failed retries by fault (b)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8,
                         "xtick.labelsize": 7, "ytick.labelsize": 7, "legend.fontsize": 7,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "xtick.direction": "out", "ytick.direction": "out", "pdf.fonttype": 42,
                         "svg.hashsalt": "uqroute", "legend.frameon": False})
    studies = data["cross"]["studies"]
    fig, (ax_a, ax_b) = plt.subplots(1, 2, figsize=(5.55, 2.45),
                                     gridspec_kw={"width_ratios": [1, 1], "wspace": 0.62})

    # (a) registered gate - matched random (point, 95% CI) over perfect-router headroom (bar)
    ys = list(range(len(FIG1_ROWS)))[::-1]
    for y, (study, arm, label, primary) in zip(ys, FIG1_ROWS):
        if study in ("A9", "A10", "A11"):  # Amendments 9-11: registered analyses
            m = data[study.lower()]["metrics"]
            gain = m["all.gate_minus_random"]
            head = m["all.oracle_minus_random"]["estimate"]
        else:
            row = studies[study]["arms"][arm]
            gain = row["registered_gate_minus_matched_random"]
            head = row["derived"]["headroom.oracle_minus_matched_random"]
        ax_a.barh(y, 100 * head, height=0.62, color=CEILING, zorder=1)
        lo, hi = (100 * v for v in gain["ci95"])
        color = FOCAL if primary else "#4a4a4a"
        ax_a.plot([lo, hi], [y, y], color=color, linewidth=1.6 if primary else 1.0, zorder=3)
        ax_a.plot(100 * gain["estimate"], y, "o", color=color, markersize=4.5 if primary else 3.5,
                  zorder=4)
    ax_a.axvline(0, color="#7f7f7f", linewidth=0.6, zorder=2)
    ax_a.axhline(ys[0] - 0.5, color="#7f7f7f", linewidth=0.5, linestyle=(0, (2, 2)))
    ax_a.set_yticks(ys, [r[2] for r in FIG1_ROWS])
    for tick, (_, _, _, primary) in zip(ax_a.get_yticklabels(), FIG1_ROWS):
        tick.set_color(FOCAL if primary else "black")
    ax_a.set_xlabel("Gain over matched random (pp)")
    ax_a.set_xlim(-3, 12.5)
    ax_a.set_ylim(-0.6, len(FIG1_ROWS) - 0.4)
    ax_a.set_title("Gate gains are bounded by what a\nperfect router could add", loc="left")
    ax_a.text(12.3, ys[1], "bar: perfect router\ndot: gate (95% CI)",
              ha="right", va="center", fontsize=7, color="#4a4a4a")
    ax_a.text(-0.40, 1.13, "a", transform=ax_a.transAxes, fontsize=9, fontweight="bold")

    # (b) Pair A original: every failed small retry, by what referral could do for it
    per = data["faults"]["arms"]["A.BFCL.original"]["per_fault"]
    keys = [k for k, _ in FAULTS][::-1]
    labels = [lab for _, lab in FAULTS][::-1]
    rescued = [per[k]["anatomy"]["rescued"] for k in keys]
    missed = [per[k]["anatomy"]["missed_rescuable"] for k in keys]
    beyond = [per[k]["anatomy"]["small_failures"] - per[k]["anatomy"]["rescuable"] for k in keys]
    broke = [per[k]["anatomy"]["referral_broke_success"] for k in keys]
    y = list(range(len(keys)))
    left = [0] * len(keys)
    for values, color, name in ((rescued, FOCAL, "rescued by gate"),
                                (missed, LIGHT, "rescuable, missed"),
                                (beyond, GREY, "not rescuable")):
        ax_b.barh(y, values, left=left, height=0.62, color=color, label=name)
        left = [a + b for a, b in zip(left, values)]
    for yy, total, b in zip(y, left, broke):
        ax_b.text(total + 0.8, yy, str(total), va="center", fontsize=7)
        if b:
            ax_b.text(total + 9.0, yy, f"{b} correct retries broken", va="center",
                      fontsize=7, color=ALARM)
    ax_b.set_yticks(y, labels)
    ax_b.set_xlabel("Failed small retries (Pair A; 78 episodes per fault)")
    ax_b.set_xlim(0, 76)
    auroc = data["signals"]["arms"]["A.BFCL.original"]["auroc"]["mean_nll"]["estimate"]
    total_failed = sum(left)
    total_rescuable = sum(rescued) + sum(missed)
    ax_b.set_title(f"NLL flags failures (AUROC {auroc:.2f}),\nbut only {total_rescuable} of "
                   f"{total_failed} are rescuable", loc="left")
    ax_b.legend(loc="upper right", bbox_to_anchor=(1.02, 1.02), handlelength=0.9,
                handletextpad=0.4, labelspacing=0.3, borderaxespad=0.1, fontsize=7)
    ax_b.text(-0.36, 1.13, "b", transform=ax_b.transAxes, fontsize=9, fontweight="bold")
    fig.savefig(FIGURES / "detection_rescue.pdf", bbox_inches="tight",
                metadata={"CreationDate": None, "ModDate": None})
    plt.close(fig)
    plt.rcdefaults()


def frontier_figure(data):
    """Exploratory: success at every referral budget, primary arm (oracle, NLL ranking, random)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fr = data["frontier"]["frontier"]
    x = [100 * g["referral"] for g in fr["grid"]]
    fig, ax = plt.subplots(figsize=(3.2, 2.2))
    for key, label, style, color in (("oracle", "Oracle", "-", "#c00000"), ("nll_rank", "Mean-NLL ranking", "-", "#1f4e79"),
                                     ("random", "Random (expected)", "--", "#a6a6a6")):
        ax.plot(x, [100 * g[key] for g in fr["grid"]], linestyle=style, linewidth=1.2, label=label, color=color)
    point = fr["gate_point"]
    ax.scatter([100 * point["referral"]], [100 * point["success"]], s=30, facecolors="none", edgecolors="black",
               zorder=5, label="Registered gate")
    ax.set_xlabel("Referred to the fallback (%)", fontsize=7)
    ax.set_ylabel("Recovery success (%)", fontsize=7)
    ax.tick_params(labelsize=6)
    ax.grid(alpha=0.3, linewidth=0.5)
    ax.legend(fontsize=6, frameon=False)
    fig.tight_layout()
    fig.savefig(FIGURES / "frontier.pdf", metadata={"CreationDate": None, "ModDate": None})
    plt.close(fig)


def main():
    data = load()
    OUT.mkdir(parents=True, exist_ok=True)
    outputs = {
        "main_table.tex": main_table(data), "contrast_table.tex": contrast_table(data),
        "n1_table.tex": n1_table(data), "cost_table.tex": cost_table(data), "numbers.tex": macros(data),
        "fault_table.tex": fault_table(data), "signal_table.tex": signal_table(data), "n2_table.tex": n2_table(data),
        "a7_table.tex": a7_table(data),
        "registered_reporting_table.tex": registered_reporting_table(data),
        "sources.tex": "\n".join(f"% {path.relative_to(ROOT).as_posix()} sha256={verified_digest(path)}"
                                 for path in INPUTS.values()),
    }
    for name, text in outputs.items():
        # typeset negative interval bounds with a math minus, as point estimates are
        text = re.sub(r"(?<=[\[ {])-(?=\d)", "$-$", text)
        (OUT / name).write_text(text + "\n", encoding="utf-8", newline="\n")
    budget_figure(data)
    headroom_figure(data)
    detection_rescue_figure(data)
    frontier_figure(data)
    print("wrote", ", ".join(sorted(outputs)), "and figures/budget_curve.pdf, figures/headroom.pdf")


if __name__ == "__main__":
    main()
