"""Summarize verified held-out evidence without performing new inference."""

import argparse
import json
import random
from hashlib import sha256
from pathlib import Path
from statistics import mean

from tools.development_audits.development_completion_v1 import calibration
from tools.development_audits.development_statistics_v1.statistics import bootstrap
from tools.development_audits.uncertainty_analysis_v1.metrics import discrimination, risk_coverage

REPO = Path(__file__).resolve().parents[2]
CONFIG = REPO / "docs/config"
MODELS = ("qwen15b", "llama3b", "qwen7b")
FALLBACK = "qwen14b_awq"
PANELS = ("official_reference_compliance", "tooleyes_relevance")
PAIR_FIELDS = ("case_key", "canonical_base_id", "benchmark", "panel", "condition", "outcome")


def read_json(path):
    return json.loads(path.read_bytes())


def correctness(row):
    score = row["official_score"]
    if score is None and row["outcome"] == "construction_blocked":
        return False
    if score is None or type(score["correct"]) is not bool:
        raise ValueError(f"Missing correctness for {row['case_key']}")
    return score["correct"]


def uncertainty(rows, fit, protocol):
    eligible = [row for row in rows if row["mean_token_nll"] is not None]
    scores = [row["mean_token_nll"] for row in eligible]
    labels = [not correctness(row) for row in eligible]
    predictions = [
        {"probability": calibration.predict(fit, score), "error": label}
        for score, label in zip(scores, labels, strict=True)
    ]
    high_confidence = [
        row for row in predictions
        if 1 - row["probability"] >= protocol["high_confidence_correctness_threshold"]
    ]
    return {
        **discrimination(labels, scores),
        **calibration.measures(predictions),
        "risk_coverage": risk_coverage(labels, scores, len(rows)),
        "high_confidence_rows": len(high_confidence),
        "high_confidence_errors": sum(row["error"] for row in high_confidence),
    }


def policy(rows, routed, *, run_small):
    selected = [row["fallback"] if row["case_key"] in routed else row["small"] for row in rows]
    attempts = []
    for row in rows:
        if row["outcome"] == "construction_blocked":
            continue
        calls = [row["small"]] if run_small else []
        if row["case_key"] in routed:
            calls.append(row["fallback"])
        attempts.append(calls)
    seconds = sum(call["request_elapsed_seconds"] for calls in attempts for call in calls)
    tokens = sum(call["usage"]["total_tokens"] for calls in attempts for call in calls)
    return {
        "correct": sum(correctness(row) for row in selected),
        "fallback_calls": len(routed),
        "small_calls": len(attempts) if run_small else 0,
        "mean_request_seconds": seconds / len(attempts),
        "total_tokens": tokens,
    }


def random_routes(keys, mandatory, selected, seeds):
    if not mandatory <= selected <= keys:
        raise ValueError(
            "Referrals must contain the mandatory cases and stay in the paired population."
        )
    optional = sorted(keys - mandatory)
    return [
        mandatory | set(random.Random(seed).sample(optional, len(selected - mandatory)))
        for seed in seeds
    ]


def analyze(rows, fit, global_cutoff, protocol):
    runnable = [row for row in rows if row["outcome"] == "returned"]
    all_keys = {row["case_key"] for row in runnable}
    mandatory = {
        row["case_key"] for row in runnable
        if not row["small"]["canonical_call_usable"] or row["small"]["mean_token_nll"] is None
    }
    optional = [row for row in runnable if row["case_key"] not in mandatory]

    def gated_keys(cutoff, score):
        return mandatory | {
            row["case_key"] for row in optional
            if cutoff is None or score(row["small"]["mean_token_nll"]) > cutoff
        }

    per_model = gated_keys(fit["model_specific_mean_nll_gate"]["threshold_inclusive"], lambda n: n)
    global_gate = gated_keys(global_cutoff, lambda n: calibration.predict(fit["calibration"], n))
    random_keys = random_routes(all_keys, mandatory, per_model, protocol["matched_random_seeds"])
    global_random_keys = random_routes(
        all_keys, mandatory, global_gate, protocol["matched_random_seeds"]
    )
    pairs = []
    for row in rows:
        key = row["case_key"]
        small, fallback = correctness(row["small"]), correctness(row["fallback"])
        gate = fallback if key in per_model else small
        shared_gate = fallback if key in global_gate else small
        expected_random = mean(fallback if key in routing else small for routing in random_keys)
        expected_global_random = mean(
            fallback if key in routing else small for routing in global_random_keys
        )
        pairs.append({
            **row,
            "gate_vs_small": gate - small,
            "gate_vs_fallback": gate - fallback,
            "gate_vs_random": gate - expected_random,
            "global_gate_vs_small": shared_gate - small,
            "global_gate_vs_random": shared_gate - expected_global_random,
        })

    def contrasts(sample):
        return {
            name: mean(row[name] for row in sample)
            for name in (
                "gate_vs_small", "gate_vs_fallback", "gate_vs_random",
                "global_gate_vs_small", "global_gate_vs_random",
            )
        }

    return {
        "rows": len(rows),
        "runnable": len(runnable),
        "forced_fallback": len(mandatory),
        "uncertainty": uncertainty([row["small"] for row in rows], fit["calibration"], protocol),
        "small_only": policy(rows, set(), run_small=True),
        "fallback_only": policy(rows, all_keys, run_small=False),
        "always_cascade": policy(rows, all_keys, run_small=True),
        "model_gate": policy(rows, per_model, run_small=True),
        "global_gate": policy(rows, global_gate, run_small=True),
        "matched_random": [
            policy(rows, routing, run_small=True) for routing in random_keys
        ],
        "global_matched_random": [
            policy(rows, routing, run_small=True) for routing in global_random_keys
        ],
        "correctness_oracle": sum(
            correctness(row["small"]) or correctness(row["fallback"]) for row in rows
        ),
        "paired_intervals": bootstrap(
            pairs, contrasts,
            repetitions=protocol["bootstrap"]["draws"], seed=protocol["bootstrap"]["seed"],
        ),
    }


def recovery_comparators(rows, protocol):
    keys = {row["episode_key"] for row in rows}
    mandatory = {
        row["episode_key"] for row in rows
        if not row["small"]["canonical_call_usable"] or row["small"]["mean_token_nll"] is None
    }
    selected = {row["episode_key"] for row in rows if row["selected_branch"] == "fallback"}
    random_keys = random_routes(keys, mandatory, selected, protocol["matched_random_seeds"])
    paired = []
    for row in rows:
        key = row["episode_key"]
        small = correctness(row["small"])
        fallback = correctness(row["fallback"])
        gated = fallback if key in selected else small
        random_correctness = mean(fallback if key in route else small for route in random_keys)
        paired.append({
            **row,
            "gate_correct": gated,
            "fallback_correct": fallback,
            "small_correct": small,
            "gate_minus_random": gated - random_correctness,
        })

    def contrasts(sample):
        return {
            "gate_vs_random": mean(row["gate_minus_random"] for row in sample),
            "gate_vs_always_cascade": mean(
                row["gate_correct"] - row["fallback_correct"] for row in sample
            ),
        }

    return {
        "forced_fallback": len(mandatory),
        "matched_random_correct": [
            sum(
                row["fallback_correct"] if row["episode_key"] in routing else row["small_correct"]
                for row in paired
            )
            for routing in random_keys
        ],
        "paired_intervals": bootstrap(
            paired, contrasts,
            repetitions=protocol["bootstrap"]["draws"], seed=protocol["bootstrap"]["seed"],
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scored_dir", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    protocol_path = CONFIG / "held_out_protocol_v1.json"
    operating_points_path = CONFIG / "static_operating_points_v1.json"
    protocol = read_json(protocol_path)
    protocol_sha = sha256(protocol_path.read_bytes()).hexdigest()
    operating_points_sha = sha256(operating_points_path.read_bytes()).hexdigest()
    if operating_points_sha != protocol["static_operating_points_sha256"]:
        raise ValueError("Static operating points differ from the approved protocol.")
    operating_points = read_json(operating_points_path)
    sources = {
        model: read_json(args.scored_dir / f"{model}_kaggle_t4_fp16.json")
        for model in MODELS
    }
    sources[FALLBACK] = read_json(args.scored_dir / f"{FALLBACK}.json")
    by_case = {
        model: {row["case_key"]: row for row in doc["rows"]} for model, doc in sources.items()
    }
    baseline = by_case[FALLBACK]
    for model, cases in by_case.items():
        if (
            not baseline
            or cases.keys() != baseline.keys()
            or len(cases) != len(sources[model]["rows"])
        ):
            raise ValueError(f"Duplicate or mismatched cases for {model}")
        for case, row in cases.items():
            if any(row[k] != baseline[case][k] for k in PAIR_FIELDS):
                raise ValueError(f"Mismatched case metadata for {model}: {case}")
    result = {
        "protocol_sha256": protocol_sha,
        "static_manifest_sha256": {model: doc["manifest_sha256"] for model, doc in sources.items()},
        "bootstrap": protocol["bootstrap"],
        "matched_random_seeds": protocol["matched_random_seeds"],
        "clean_descriptive": {},
        "static": {},
    }
    for model, cases in by_case.items():
        clean = [row for row in cases.values() if row["condition"] == "clean"]
        result["clean_descriptive"][model] = {
            panel: {
                "rows": sum(row["panel"] == panel for row in clean),
                "correct": sum(correctness(row) for row in clean if row["panel"] == panel),
            }
            for panel in PANELS
        }
    shared_fit = operating_points["global_calibrated_error_probability_gates_by_panel"]
    confirmatory_condition = protocol["static_confirmatory_population"]
    for model in MODELS:
        result["static"][model] = {}
        for panel in PANELS:
            rows = [
                {**row, "small": by_case[model][key], "fallback": row}
                for key, row in baseline.items()
                if row["panel"] == panel and row["condition"] == confirmatory_condition
            ]
            result["static"][model][panel] = analyze(
                rows, operating_points["model_fits"][model][panel],
                shared_fit[panel]["threshold_inclusive"],
                protocol,
            )
    recovery = read_json(args.scored_dir / "UQRoute_TC_Held_Out_Recovery_Results.json")
    if protocol_sha != recovery["protocol_sha256"]:
        raise ValueError("Recovery scores use a different protocol.")
    result["recovery"] = {key: value for key, value in recovery.items() if key != "per_episode"}
    for model in MODELS:
        episodes = recovery["per_episode"][model]["episode_rows"]
        for panel, summary in result["recovery"]["models"][model]["panels"].items():
            rows = [
                row for row in episodes
                if row["panel"] == panel and row["injection_status"] == "injected"
            ]
            if len(rows) != summary["episodes"]:
                raise ValueError(f"Missing injected episodes for {model}: {panel}")
            summary.update(recovery_comparators(rows, protocol))
    with args.output.open("w", encoding="utf-8", newline="\n") as destination:
        json.dump(result, destination, indent=2, allow_nan=False)
        destination.write("\n")


if __name__ == "__main__":
    main()
