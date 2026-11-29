"""Freeze and replay one Qwen 7B post-fault development candidate using saved replies."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import statistics
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path[:0] = [
    str(REPO / "src"),
    str(HERE.parent / "grouped_routing_v1"),
    str(HERE.parent / "grouped_routing_intervals_v1"),
]

from intervals import make_plan, percentile  # noqa: E402
from validation import assign_folds, fit_cap, validate_cap  # noqa: E402

from uqroute_tc.routing.development import (  # noqa: E402
    PairedCase,
    SavedOutcome,
    Usage,
    evaluate,
    random_keys,
)
from uqroute_tc.routing.recovery import RecoveryEvidence, RecoveryState, next_step  # noqa: E402

RAW_SHA = "eab859757910e3cc2beb07afed78319e09d49144b326d8ea0bb441be5062efcd"
SCORE_SHA = "53133fe7178792df43177208f2dfab95ccfe03c949139d5bab493e390f57ef05"
SPLIT_SHA = "688c1013d8fe9d5c1b454d14d4cbe215659e48adc7bdfd63175580e83e2eb0db"
PRIMARY = "official_reference_compliance"
CAP = 0.75
USAGE_FIELDS = ("prompt_tokens", "completion_tokens", "elapsed_seconds")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def indexed(rows, field):
    result = {r[field]: r for r in rows}
    require(len(result) == len(rows), f"Duplicate {field}")
    return result


def load_inputs(raw_archive, score_archive):
    raw, scored = raw_archive.read_bytes(), score_archive.read_bytes()
    require(sha(raw) == RAW_SHA and sha(scored) == SCORE_SHA, "Final development archive differs")
    with ZipFile(io.BytesIO(scored)) as archive:
        rows = list(csv.DictReader(io.StringIO(archive.read("paired_results.csv").decode())))
        summary = json.loads(archive.read("summary.json"))
    with ZipFile(io.BytesIO(raw)) as archive:
        fallback = indexed(json.loads(archive.read("replay/records.json")), "request_id")
        parent = archive.read("parent/transfer.zip")
        require(
            sha(parent) == summary["provenance"]["parent_archive_sha256"], "Parent archive differs"
        )
    with ZipFile(io.BytesIO(parent)) as archive:
        small = indexed(json.loads(archive.read("replay/records.json")), "request_id")
        episodes = indexed(json.loads(archive.read("prepared/episodes.json")), "episode_key")
    require(
        len(rows) == len(small) == len(fallback) == 834
        and len(indexed(rows, "request_id")) == 834
        and {r["request_id"] for r in rows} == set(fallback)
        and {r["paired_small_request_id"] for r in rows} == set(small),
        "Expected 834 uniquely paired replies",
    )
    return rows, small, fallback, episodes, summary


def outcome(record, score):
    require(
        record["ledger_state"] == "injected_response_saved"
        and record["transition_injected"] is True
        and record["http_status"] == 200
        and score in {"True", "False"},
        "Replay requires observed injected, scored, successful requests",
    )
    validation = record["validation"]
    tokens = record["usage"]
    return SavedOutcome(
        score == "True",
        validation["status"],
        validation["parser_status"] == "calls" and bool(validation["parsed_calls_json_view"]),
        Usage(tokens["prompt_tokens"], tokens["completion_tokens"], record["elapsed_seconds"]),
    )


def cases_from_inputs(rows, small, fallback, episodes):
    cases, initial = [], {}
    for row in rows:
        left = small[row["paired_small_request_id"]]
        right = fallback[row["request_id"]]
        ep = episodes[row["episode_key"]]
        require(
            left["episode_key"] == right["episode_key"] == ep["episode_key"]
            and left["context_messages_sha256"]
            == right["context_messages_sha256"]
            == ep["context_messages_sha256"]
            and ep["injection_eligible"] is True
            and ep["population"] == "primary"
            and ep["split"] == "development"
            and all(
                row[k] == left[k] == right[k] == ep[k]
                for k in ("benchmark", "fault_type", "canonical_base_id")
            ),
            "Episode, fault context, or development split differs",
        )
        val = left["validation"]["whole_output_scores"] or {}
        key = row["request_id"]
        cases.append(
            PairedCase(
                key,
                ep["canonical_base_id"],
                ep["benchmark"],
                row["panel"],
                "primary",
                "development",
                val.get("mean_token_nll"),
                outcome(left, row["small_reference_match"]),
                outcome(right, row["fallback_reference_match"]),
            )
        )
        initial[key] = Usage(
            ep["initial_usage"]["prompt_tokens"],
            ep["initial_usage"]["completion_tokens"],
            ep["initial_request_elapsed_seconds"],
        )
    return cases, initial


def cost_summary(cases, initial, escalated):
    rows = len(cases)
    by_stage = {
        "initial_qwen7b": [initial[r.case_key] for r in cases],
        "post_fault_qwen7b": [r.small.usage for r in cases],
        "post_fault_qwen14b": [r.fallback.usage for r in cases if r.case_key in escalated],
    }
    stages = {}
    for stage, usages in by_stage.items():
        totals = {}
        for field in USAGE_FIELDS:
            values = [getattr(usage, field) for usage in usages]
            require(None not in values, f"Missing {field} for {stage}")
            totals[field] = sum(values)
        stages[stage] = {"calls": len(usages), **totals}
    matches = sum(
        (r.fallback if r.case_key in escalated else r.small).reference_correct for r in cases
    )
    totals = {
        field: sum(stage[field] for stage in stages.values()) for field in ("calls", *USAGE_FIELDS)
    }
    return {
        "rows": rows,
        "reference_matches": matches,
        "match_fraction": matches / rows,
        "fallback_calls": len(escalated),
        "fallback_fraction": len(escalated) / rows,
        "all_policy_calls": 2 * rows + len(escalated),
        "usage_by_stage": stages,
        "usage_totals": totals,
        "calls_per_match": totals["calls"] / matches if matches else None,
    }


def conditional_accuracy_interval(cases, selected, baseline, plan):
    groups = {g: [0, 0] for g in plan["groups"]}
    for row in cases:
        v = groups[(row.benchmark, row.canonical_group)]
        a = row.fallback if row.case_key in selected else row.small
        b = row.fallback if row.case_key in baseline else row.small
        v[0] += 1
        v[1] += int(a.reference_correct) - int(b.reference_correct)
    vectors = [groups[g] for g in plan["groups"]]
    draws = []
    for draw in plan["draws"]:
        denominator = sum(vectors[i][0] * weight for i, weight in draw)
        numerator = sum(vectors[i][1] * weight for i, weight in draw)
        draws.append(100 * numerator / denominator)
    return [percentile(draws, 0.025), percentile(draws, 0.975)]


def matched_random_counts(cases, forced, selected, assignment, folds, seeds):
    partitions = [
        [
            r
            for r in cases
            if r.case_key not in forced and assignment[(r.benchmark, r.canonical_group)] == fold
        ]
        for fold in range(folds)
    ]
    matches = []
    for seed in seeds:
        keys = set(forced)
        for rows in partitions:
            count = sum(r.case_key in selected for r in rows)
            if rows:
                keys |= random_keys(rows, count, seed)
        require(len(keys) == len(selected), "Random escalation budget differs")
        matches.append(
            sum((r.fallback if r.case_key in keys else r.small).reference_correct for r in cases)
        )
    return {
        "reference_matches_by_seed": dict(zip(seeds, matches, strict=True)),
        "mean_reference_matches": statistics.mean(matches),
        "range": [min(matches), max(matches)],
    }


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--raw-archive", type=Path, required=True)
    args.add_argument("--score-archive", type=Path, required=True)
    args.add_argument("--output", type=Path, required=True)
    opts = args.parse_args()
    rows, small, fallback, episodes, prior = load_inputs(opts.raw_archive, opts.score_archive)
    joined, initial = cases_from_inputs(rows, small, fallback, episodes)
    cases = [r for r in joined if r.panel == PRIMARY]
    keys = {r.case_key for r in cases}
    forced = {r.case_key for r in cases if not r.small.usable or r.small_mean_nll is None}
    require(len(cases) == prior["scores"][PRIMARY]["pairs"] == 618, "Primary scoring panel differs")
    rules = json.loads((HERE.parent / "grouped_routing_v1/policy.json").read_bytes())
    config = json.loads((HERE.parent / "grouped_routing_intervals_v1/policy.json").read_bytes())
    folds, seed, seeds = rules["folds"], rules["fold_seed"], rules["random_seeds"]
    assignment = assign_folds(cases, folds, seed)
    oof = validate_cap(cases, assignment, CAP, folds, tuple(seeds))
    require(
        oof["gated"]["complete_oof_coverage"],
        "Candidate did not cover the entire development cohort",
    )
    selected = {
        p["case_key"] for p in oof["gated"]["predictions"] if p["output_role"] == "fallback"
    }
    fitted = fit_cap(cases, CAP)
    require(
        fitted["feasible"] and fitted["threshold"] is not None,
        "Cannot freeze the development policy",
    )
    fixed = evaluate(cases, "gated", threshold=fitted["threshold"])
    fixed_selected = {p["case_key"] for p in fixed["predictions"] if p["output_role"] == "fallback"}
    require(forced <= selected and forced <= fixed_selected, "Mandatory escalation omitted")
    for row in cases:
        context = fallback[row.case_key]["context_messages_sha256"]
        evidence = RecoveryEvidence(
            context, row.small.evidence_status, row.small.has_parsed_call, row.small_mean_nll
        )
        state = RecoveryState(context, True, small_intent=True, small_response=evidence)
        expected = (
            "plan_fault_conditioned_fallback"
            if row.case_key in fixed_selected
            else "accept_fault_conditioned_small"
        )
        require(next_step(state, fitted["threshold"]) == expected, "Recovery gate mismatch")
    plan = make_plan(cases, config["replicates"], config["bootstrap_seed"])

    statistics_by_policy = {
        name: cost_summary(cases, initial, subset)
        for name, subset in (
            ("small_only", set()),
            ("automatic_escalation_only", forced),
            ("mean_nll_out_of_fold", selected),
            ("always_cascade", keys),
        )
    }
    require(
        statistics_by_policy["small_only"]["reference_matches"]
        == prior["scores"][PRIMARY]["small_matches"]
        and statistics_by_policy["always_cascade"]["reference_matches"]
        == prior["scores"][PRIMARY]["fallback_matches"]
        and statistics_by_policy["mean_nll_out_of_fold"]["reference_matches"]
        == oof["gated"]["known_matches_evaluated"],
        "Replay disagrees with verified score or fold accounting",
    )
    exploratory_caps = {}
    for cap in (0.65, CAP, 0.90):
        replay = oof if cap == CAP else validate_cap(cases, assignment, cap, folds, tuple(seeds))
        gate = replay["gated"]
        require(gate["complete_oof_coverage"], f"Missing OOF coverage for cap {cap}")
        exploratory_caps[str(cap)] = {
            "reference_matches": gate["known_matches_evaluated"],
            "fallback_calls": gate["fallback_rows"],
        }

    split_raw = (REPO / "docs/splits/group_split_v1.json").read_bytes().replace(b"\r\n", b"\n")
    require(sha(split_raw) == SPLIT_SHA, "Task 1 split fingerprint differs")
    split = json.loads(split_raw)
    require(
        split["benchmark_revision"] == prior["provenance"]["benchmark_revision"],
        "Benchmark revision differs",
    )
    group_counts = split["group_counts"]["primary"]
    tooleyes_counts = split["stratum_group_counts"]["primary"]["tooleyes"]
    policy = {
        "scope": "Qwen 7B to Qwen 14B AWQ recovery on the primary reference-compliance panel.",
        "status": "candidate_frozen_from_development",
        "selection_timing": (
            "The 75% target was chosen after inspecting development results "
            "and an exploratory cap sweep."
        ),
        "selection_rationale": (
            "The 75% cap improved on the 65% reference match count. "
            "The 90% cap added calls with no added matches."
        ),
        "training_escalation_target": CAP,
        "score": "mean_token_nll from the returned post-fault Qwen 7B output",
        "threshold": fitted["threshold"],
        "accept": (
            "Complete response with a canonical parsed call and eligible mean NLL "
            "at or below the threshold."
        ),
        "otherwise": (
            "For a known returned response, call the fallback once with the same "
            "fault-conditioned history and use its terminal output."
        ),
        "unknown_or_incomplete_submission": (
            "Preserve unknown status and stop that episode without retry."
        ),
        "budget_semantics": (
            "Training-only cap. Report realized escalation on evaluation data. "
            "Mandatory referrals take priority."
        ),
        "fit": fitted,
        "benchmark_revision": prior["provenance"]["benchmark_revision"],
        "split": {
            "sha256_lf": SPLIT_SHA,
            "development_reference_groups": len(assignment),
            "held_out_reference_groups_before_injection_check": (
                group_counts["test"] - tooleyes_counts["test"]
            ),
            "held_out_tooleyes_groups": tooleyes_counts["test"],
        },
        "evidence": {
            "t4_export_sha256": RAW_SHA,
            "scoring_archive_sha256": SCORE_SHA,
            "recovery_kernel_sha256": sha(
                (REPO / "src/uqroute_tc/routing/recovery.py").read_bytes()
            ),
            "gate_sha256": sha((REPO / "src/uqroute_tc/routing/development.py").read_bytes()),
        },
    }
    results = {
        "scope": "Retrospective five-fold grouped development replay on saved post-fault replies",
        "rows": len(cases),
        "groups": len(assignment),
        "mandatory_escalations": len(forced),
        "tool_eyes_relevance_pairs_outside_primary_replay": len(joined) - len(cases),
        "plans_without_injection": len(episodes) - len(joined),
        "policies": statistics_by_policy,
        "exploratory_training_caps": exploratory_caps,
        "matched_random_with_same_mandatory_referrals": matched_random_counts(
            cases, forced, selected, assignment, folds, seeds
        ),
        "accuracy_difference_pp_conditional_95_percentile": {
            name: conditional_accuracy_interval(cases, selected, subset, plan)
            for name, subset in (("automatic_escalation_only", forced), ("always_cascade", keys))
        },
        "bootstrap": {
            "replicates": plan["replicates"],
            "seed": plan["seed"],
            "unit": (
                "Canonical base-task group resampled within benchmark, "
                "conditional on the original out-of-fold decisions."
            ),
        },
        "grouped_fits": oof["folds"],
        "full_development_fit_descriptive": cost_summary(cases, initial, fixed_selected),
        "accounting_scope": (
            "One initial call per scenario, one post-fault Qwen 7B call, and one Qwen 14B "
            "call if escalated. Saved request seconds are scenario sums from recorded L4/T4 "
            "runs. Live latency, billed GPU time and rate assumptions require separate evidence."
        ),
        "held_out_cases_read": 0,
    }
    payload = json.dumps(policy, sort_keys=True, indent=2, allow_nan=False) + "\n"
    results["policy_sha256"] = sha(payload.encode())
    with ZipFile(opts.output, "x", ZIP_DEFLATED) as archive:
        archive.writestr(ZipInfo("policy.json"), payload, compress_type=ZIP_DEFLATED)
        archive.writestr(
            ZipInfo("development_replay.json"),
            json.dumps(results, sort_keys=True, indent=2, allow_nan=False) + "\n",
            compress_type=ZIP_DEFLATED,
        )
    print(json.dumps({"threshold": fitted["threshold"], "results": results}, indent=2))


if __name__ == "__main__":
    main()
