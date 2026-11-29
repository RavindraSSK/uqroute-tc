"""Compare development recovery gates with matched saved replies on CPU."""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "qwen7b_recovery_routing_v1"))
import replay as common  # noqa: E402

COMBINED_SHA = "1019c0076174c746f3563029d229d5b85089ef9576d593fd0a8399e3e92a4b7a"
CAPS = (0.1, 0.25, 0.5, 0.65, 0.75, 0.9)
RAW_SHA = {
    "qwen15b": "cb1c7987c8efb56a71aaf1c25350a8f7b900a9d4861aa3ebfa66ee3b421541b6",
    "llama3b": "208690486b2f2f87cdc6f4c7283e7f621096d76b39099a9b33e69314d6674a46",
    "qwen7b": common.RAW_SHA,
}


def load_model(model, path, rows, provenance):
    raw = path.read_bytes()
    common.require(common.sha(raw) == RAW_SHA[model], f"{model} archive differs")
    with ZipFile(io.BytesIO(raw)) as archive:
        fallback = common.indexed(json.loads(archive.read("replay/records.json")), "request_id")
        parent = archive.read("parent/transfer.zip")
        if model != "qwen7b":
            common.require(
                common.sha(parent) == provenance[model]["parent_archive_sha256"],
                "Parent archive differs",
            )
    with ZipFile(io.BytesIO(parent)) as archive:
        small = common.indexed(json.loads(archive.read("replay/records.json")), "request_id")
        episodes = common.indexed(json.loads(archive.read("prepared/episodes.json")), "episode_key")
    common.require(
        len(rows) == len(fallback) == len(small)
        and {r["request_id"] for r in rows} == set(fallback)
        and {r["paired_small_request_id"] for r in rows} == set(small),
        "Scored pairs differ from saved records",
    )
    return common.cases_from_inputs(rows, small, fallback, episodes)


def panel_replay(cases, initial, rules, bootstrap, baseline):
    keys = {r.case_key for r in cases}
    forced = {r.case_key for r in cases if not r.small.usable or r.small_mean_nll is None}
    folds, seed, seeds = rules["folds"], rules["fold_seed"], tuple(rules["random_seeds"])
    assignment = common.assign_folds(cases, folds, seed)
    plan = common.make_plan(cases, bootstrap["replicates"], bootstrap["bootstrap_seed"])
    basic = {
        "small_only": set(),
        "automatic_escalation_only": forced,
        "always_cascade": keys,
    }
    statuses = {name: common.cost_summary(cases, initial, subset) for name, subset in basic.items()}
    common.require(
        statuses["small_only"]["reference_matches"] == baseline["small_matches"]
        and statuses["always_cascade"]["reference_matches"] == baseline["fallback_matches"],
        "Replay does not match the scoring baselines",
    )
    caps = {}
    for cap in CAPS:
        replay = common.validate_cap(cases, assignment, cap, folds, seeds)
        gate = replay["gated"]
        result = {
            "complete_oof_coverage": gate["complete_oof_coverage"],
            "evaluated_rows": gate["evaluated_rows"],
            "folds": replay["folds"],
        }
        if gate["complete_oof_coverage"]:
            selected = {
                p["case_key"] for p in gate["predictions"] if p["output_role"] == "fallback"
            }
            result["policy"] = common.cost_summary(cases, initial, selected)
            common.require(
                forced <= selected
                and len(selected) == gate["fallback_rows"]
                and result["policy"]["reference_matches"] == gate["known_matches_evaluated"],
                "Out-of-fold policy accounting differs",
            )
            result["matched_random"] = common.matched_random_counts(
                cases, forced, selected, assignment, folds, seeds
            )
            result["conditional_95_percentile_delta_pp"] = {
                name: common.conditional_accuracy_interval(cases, selected, subset, plan)
                for name, subset in basic.items()
            }
        caps[str(cap)] = result
    return {
        "cases": len(cases),
        "groups": len(assignment),
        "automatic_escalation_cases": len(forced),
        "baselines": statuses,
        "training_caps": caps,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("scored", "qwen15b", "llama3b", "qwen7b", "output"):
        parser.add_argument(f"--{arg}", type=Path, required=True)
    opts = parser.parse_args()
    scored = opts.scored.read_bytes()
    common.require(common.sha(scored) == COMBINED_SHA, "Pinned scoring archive differs")
    with ZipFile(io.BytesIO(scored)) as archive:
        rows = list(csv.DictReader(io.StringIO(archive.read("paired_results.csv").decode())))
        scoring = json.loads(archive.read("summary.json"))
    common.require(len(rows) == scoring["pairs_in_combined_table"] == 2382, "Pair count differs")
    rules = json.loads((HERE.parent / "grouped_routing_v1/policy.json").read_bytes())
    bootstrap = json.loads((HERE.parent / "grouped_routing_intervals_v1/policy.json").read_bytes())
    models = {}
    for model in RAW_SHA:
        cases, initial = load_model(
            model,
            getattr(opts, model),
            [r for r in rows if r["small_model"] == model],
            scoring["provenance"],
        )
        models[model] = {
            panel: panel_replay(
                [r for r in cases if r.panel == panel], initial, rules, bootstrap, baseline
            )
            for panel, baseline in scoring["models"][model]["panels"].items()
        }
    result = {
        "scope": "Exploratory grouped out-of-fold development replay using saved post-fault pairs",
        "held_out_cases_read": 0,
        "generation_requests_sent": 0,
        "fitted_deployment_thresholds": 0,
        "paired_scoring_archive_sha256": COMBINED_SHA,
        "raw_archives_sha256": RAW_SHA,
        "grouped_folds": rules["folds"],
        "group_assignment_seed": rules["fold_seed"],
        "bootstrap_replicates": bootstrap["replicates"],
        "bootstrap_seed": bootstrap["bootstrap_seed"],
        "interval_scope": "Paired group bootstrap conditional on fixed out-of-fold routing.",
        "cost_scope": (
            "Scenario-level calls and tokens include the initial attempt. "
            "Saved request durations combine recorded hardware and conditions."
        ),
        "models": models,
    }
    with opts.output.open("x") as stream:
        json.dump(result, stream, sort_keys=True, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
