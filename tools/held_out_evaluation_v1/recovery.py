"""Create recovery plans from occupied clean slots and matched post-fault evidence."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from tools.development_audits.full_development_scoring_v1 import score_full as evidence
from tools.development_audits.recovery_fallback_smoke_v1.ledger import json_once
from tools.held_out_evaluation_v1.execution import digest, load_plan, replay
from tools.held_out_evaluation_v1.plan import load_frozen, write_plan
from uqroute_tc.routing.recovery import fault_context


def make_recovery_rows(model_key, anchor_rows, states, templates, parser, fallback_model):
    episodes, small, fallback = [], [], []
    for row in anchor_rows:
        key = row["case_key"]
        status, raw, _ = states[key]
        if status == "unattempted":
            raise ValueError("Complete the clean static anchor ledger before preparing recovery")
        initial = None
        if status == "returned":
            try:
                initial = evidence.loads(raw)["choices"][0]["message"]["content"]
            except (TypeError, KeyError, IndexError, ValueError):
                initial = None
        parsed = parser(initial, row["benchmark"]) if isinstance(initial, str) else []
        for fault in sorted(templates):
            episode = digest([model_key, key, fault])
            record = {
                "episode_key": episode,
                "initial_model_key": model_key,
                "initial_case_key": key,
                "canonical_base_id": row["canonical_base_id"],
                "benchmark": row["benchmark"],
                "fault_type": fault,
            }
            if status in {"submission_unknown", "response_unknown"} or (
                status == "returned" and not isinstance(initial, str)
            ):
                episodes.append(record | {"injection_status": "initial_unknown", "reason": status})
                continue
            context = fault_context(
                row["request"]["messages"],
                initial or "",
                parsed,
                fault,
                templates,
                initial_error=status == "http_error",
            )
            if not context["injection_eligible"]:
                episodes.append(
                    record | {"injection_status": "no_fault_injected", "reason": context["reason"]}
                )
                continue
            episodes.append(
                record
                | {
                    "injection_status": "eligible_pending",
                    "context_messages_sha256": context["messages_sha256"],
                }
            )
            for stage, target_model, output in (
                ("postfault_small", row["request"]["model"], small),
                ("postfault_fallback", fallback_model, fallback),
            ):
                body = row["request"] | {"model": target_model, "messages": context["messages"]}
                output.append(
                    row
                    | {
                        "initial_case_key": key,
                        "case_key": digest([episode, stage]),
                        "episode_key": episode,
                        "messages_sha256": context["messages_sha256"],
                        "request": body,
                        "request_sha256": digest(body),
                    }
                )
    return episodes, small, fallback


def prepare_small(static_plan, static_sha, static_ledger, output):
    manifest, rows, _, _, _ = load_plan(static_plan, static_sha)
    if manifest["stage"] != "static" or manifest["model_key"] == "qwen14b_awq":
        raise ValueError("A small model static ledger is required")
    _, approval, _, models, templates, workflow, _, parser, _ = load_frozen()
    model_key = manifest["model_key"]
    states = replay(static_ledger, rows, static_sha)
    anchors = [row for row in rows if row["source_file"] == "clean.jsonl"]
    if len(anchors) != 59:
        raise ValueError("Expected all 59 constructed clean anchors")
    episodes, small, fallback = make_recovery_rows(
        model_key, anchors, states, templates, parser, models["qwen14b_awq"]["model_id"]
    )
    output.mkdir(parents=True, exist_ok=False)
    small_sha = write_plan(
        workflow,
        output / "postfault_small",
        model_key,
        "postfault_small",
        small,
        approval,
        static_sha,
    )
    cohort = {"small_plan_sha256": small_sha, "episodes": episodes, "fallback_candidates": fallback}
    json_once(output / "cpu_recovery_cohort.json", cohort)
    return {
        "postfault_small_manifest_sha256": small_sha,
        "postfault_small_requests": len(small),
        "cpu_recovery_cohort_sha256": evidence.sha(
            evidence.regular(output / "cpu_recovery_cohort.json")
        ),
        "episode_planning_status": dict(Counter(row["injection_status"] for row in episodes)),
    }


def prepare_fallback(small_plan, small_sha, small_ledger, cohort_file, cohort_sha, output):
    manifest, rows, _, _, _ = load_plan(small_plan, small_sha)
    if manifest["stage"] != "postfault_small":
        raise ValueError("A bound post-fault small plan is required")
    cohort = evidence.loads(evidence.checked(cohort_file, cohort_sha, {}))
    if cohort["small_plan_sha256"] != small_sha:
        raise ValueError("Recovery cohort does not match this plan")
    states = replay(small_ledger, rows, small_sha) if rows else {}
    by_episode = {row["episode_key"]: row for row in rows}
    if len(by_episode) != len(rows) or set(by_episode) != {
        row["episode_key"] for row in cohort["fallback_candidates"]
    }:
        raise ValueError("Unmatched recovery histories")
    plan = []
    for candidate in cohort["fallback_candidates"]:
        parent = by_episode[candidate["episode_key"]]
        status = states[parent["case_key"]][0]
        if status == "unattempted":
            raise ValueError("Finish the post-fault small plan before preparing matched fallback")
        if (
            parent["messages_sha256"] != candidate["messages_sha256"]
            or parent["request"]["messages"] != candidate["request"]["messages"]
        ):
            raise ValueError("Fallback context differs from the corresponding small request")
        if status in {"returned", "http_error"}:
            plan.append(candidate)
    _, approval, _, _, _, workflow, *_ = load_frozen()
    output.mkdir(parents=True, exist_ok=False)
    fallback_sha = write_plan(
        workflow,
        output / "postfault_fallback",
        "qwen14b_awq",
        "postfault_fallback",
        plan,
        approval,
        small_sha,
    )
    result = {
        "postfault_fallback_manifest_sha256": fallback_sha,
        "postfault_fallback_requests": len(plan),
        "occupied_postfault_small_states": dict(
            Counter(status for status, _, _ in states.values())
        ),
        "cpu_recovery_cohort_sha256": cohort_sha,
    }
    json_once(output / "fallback_preparation_summary.json", result)
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage", choices=("small", "fallback"))
    cli.add_argument("--parent-plan", type=Path, required=True)
    cli.add_argument("--parent-manifest-sha256", required=True)
    cli.add_argument("--parent-ledger", type=Path, required=True)
    cli.add_argument("--cohort", type=Path)
    cli.add_argument("--cohort-sha256")
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    if args.stage == "small":
        result = prepare_small(
            args.parent_plan, args.parent_manifest_sha256, args.parent_ledger, args.output
        )
    else:
        if args.cohort is None or args.cohort_sha256 is None:
            cli.error("Fallback preparation requires the verified recovery cohort")
        result = prepare_fallback(
            args.parent_plan,
            args.parent_manifest_sha256,
            args.parent_ledger,
            args.cohort,
            args.cohort_sha256,
            args.output,
        )
    print(evidence.canonical(result))


if __name__ == "__main__":
    main()
