"""Approve-once binding, primary test export and reference-free request preparation."""

from __future__ import annotations

import argparse
import importlib
import subprocess
import sys
from collections import Counter
from pathlib import Path

from tools.development_audits.full_development_scoring_v1 import score_full
from tools.development_audits.full_development_v1.common import SOURCE_FILES
from tools.development_audits.recovery_development_v1.prepare import released_templates
from tools.held_out_evaluation_v1.partition import partition

REPO = Path(__file__).resolve().parents[2]
FREEZE = REPO / "docs/config/held_out_protocol_v1.json"
STATIC_FIT = REPO / "docs/config/static_operating_points_v1.json"
RULES = "tools/development_audits/full_development_v1"


def load_frozen():
    approval = score_full.regular(FREEZE)
    config = score_full.loads(approval)
    if config["status"] != "approved" or config["population"] != "primary_test":
        raise ValueError("Approved primary-test protocol required")
    fit = score_full.loads(
        score_full.checked(STATIC_FIT, config["static_operating_points_sha256"], {})
    )
    if (
        fit["held_out_content_used"] is not False
        or fit["routing_training_cap"] != config["static_training_escalation_cap"]
    ):
        raise ValueError("Approved static fitting scope differs")
    workflow, frozen, parser, scorer = score_full.load_dependencies(REPO, score_full.policy())
    sources = workflow.source_bytes(REPO)
    task = score_full.loads(sources["docs/config/task1_single_sample_v1.json"])
    if (task["benchmark"]["revision"], task["benchmark"]["split_sha256"]) != (
        config["benchmark_revision"],
        config["split_sha256"],
    ):
        raise ValueError("Protocol and Task 1 benchmark differ")
    errors = released_templates(sources[f"{RULES}/official_runner.py"].decode())
    models_by_id = {model["model_id"]: model for model in task["models"]}
    models = {key: models_by_id[model_id] for key, model_id in workflow.MODELS.items()}
    return config, score_full.sha(approval), task, models, errors, workflow, frozen, parser, scorer


def committed_command(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True)
    return result.stdout


def read_benchmark(benchmark, task):
    """Use pinned Git blobs directly, independently of worktree mutations."""
    revision = task["benchmark"]["revision"]
    data_dir = task["benchmark"]["data_directory"]
    if committed_command(benchmark, "rev-parse", "HEAD").decode().strip() != revision:
        raise ValueError("Benchmark checkout must be at the frozen revision")
    tracked = committed_command(benchmark, "ls-tree", "-r", "--name-only", revision, "--", data_dir)
    paths = {f"{data_dir}/{name}" for name in SOURCE_FILES}
    if set(tracked.decode().splitlines()) != paths:
        raise ValueError("Static benchmark source inventory differs")
    return {
        name: committed_command(benchmark, "show", f"{revision}:{data_dir}/{name}")
        for name in SOURCE_FILES
    }


def construct(prompts, references):
    """Preserve construction blocks and build the reference audit independently."""
    for name in (
        "audit_development.py",
        "repair.py",
        "base_adapter.py",
        "reference_rules.py",
        "schema_rules.py",
        "common.py",
        "identity_v1.py",
    ):
        path = f"{RULES}/{name}"
        if score_full.regular(REPO / path).replace(b"\r\n", b"\n") != committed_command(
            REPO, "show", f"HEAD:{path}"
        ):
            raise ValueError("Reviewed prompt/audit implementation differs")
    sys.path.insert(0, str(REPO / RULES))
    try:
        audit = importlib.import_module("audit_development")
    finally:
        sys.path.pop(0)
    if Path(audit.__file__).resolve() != REPO / RULES / "audit_development.py":
        raise ValueError("Unexpected prompt/audit module")
    build_messages = audit.load_builder()
    ref_index = score_full.unique_index(references)
    candidates = []
    inventory = []
    for record in prompts:
        sample = record["sample"]
        key = record["case_key"]
        row = {k: v for k, v in record.items() if k != "sample"}
        reference = ref_index[key]
        row["reference_sha256"] = score_full.sha(score_full.canonical(reference).encode())
        try:
            candidate = audit.build(sample["benchmark"], build_messages(sample), sample["tools"])
            if [message["role"] for message in candidate["messages"]] != ["system", "user"]:
                raise ValueError("Unexpected corrected prediction boundary")
        except (ValueError, TypeError, KeyError, SyntaxError, IndexError) as exc:
            row.update(construction_status="blocked", construction_reason=type(exc).__name__)
        else:
            row.update(
                construction_status="candidate", messages_sha256=candidate["messages_sha256"]
            )
            review = audit.audit_case(reference | {"benchmark": row["benchmark"]}, candidate)
            if review["changes_official_labels"] is not False or review["excluded"] is not False:
                raise ValueError(
                    "Reference audit must preserve the approved outcomes and population"
                )
            row["reference_audit"] = review
            candidates.append(
                candidate | {k: row[k] for k in ("case_key", "canonical_base_id", "benchmark")}
            )
        inventory.append(row)
    return candidates, inventory


def report_counts(inventory, faults):
    counts = Counter()
    for row in inventory:
        condition = "clean" if row["source_file"] == "clean.jsonl" else "perturbed"
        panel = (
            "tooleyes_relevance"
            if row["benchmark"] == "tooleyes"
            else "official_reference_compliance"
        )
        counts[(condition, panel, row["construction_status"])] += 1
    return {
        "source_rows": len(inventory),
        "canonical_groups": len({row["canonical_base_id"] for row in inventory}),
        "by_condition_panel_and_status": {
            "/".join(key): value for key, value in sorted(counts.items())
        },
        "static_requests_per_model": sum(v for k, v in counts.items() if k[2] == "candidate"),
        "maximum_recovery_episodes_per_small_model_after_construction": len(faults)
        * sum(v for k, v in counts.items() if k[0] == "clean" and k[2] == "candidate"),
        "model_requests_sent": 0,
    }


def write_plan(workflow, folder, model_key, stage, requests, approval_sha, parent_sha=None):
    manifest = {
        "protocol_sha256": approval_sha,
        "model_key": model_key,
        "stage": stage,
        "requests_sha256": workflow.digest(requests),
        "request_count": len(requests),
        "parent_sha256": parent_sha,
    }
    workflow.fresh_directory(folder, {"manifest.json": manifest, "requests.json": requests})
    return workflow.sha(workflow.read(folder / "manifest.json"))


def prepare(benchmark, destination):
    config, approval_sha, task, models, errors, workflow, *_ = load_frozen()
    split_path = REPO / task["benchmark"]["split_manifest"]
    split = score_full.loads(score_full.checked(split_path, config["split_sha256"], {}))
    sources = read_benchmark(benchmark, task)
    prompts, references = partition(
        [(name, data.splitlines(keepends=True)) for name, data in sources.items()], split
    )
    candidates, inventory = construct(prompts, references)
    counts = report_counts(inventory, errors)
    ref_index = score_full.unique_index(inventory)
    destination.mkdir(parents=True, exist_ok=False)
    cpu = destination / "cpu_scoring"
    workflow.fresh_directory(cpu, {"inventory.json": inventory, "references.json": references})
    plan_hashes = {}
    for key, model in models.items():
        requests = workflow.make_requests(candidates, ref_index, model, task["single_sample"])
        plan_hashes[key] = write_plan(
            workflow, destination / "static" / key, key, "static", requests, approval_sha
        )
    report = counts | {
        "protocol_sha256": approval_sha,
        "source_sha256": {name: score_full.sha(raw) for name, raw in sources.items()},
        "static_plan_sha256": plan_hashes,
        "cpu_scoring_files_sha256": {
            name: workflow.sha(workflow.read(cpu / name))
            for name in ("inventory.json", "references.json")
        },
    }
    workflow.json_once(destination / "preparation_summary.json", report)
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--benchmark", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    print(score_full.canonical(prepare(args.benchmark, args.output)))


if __name__ == "__main__":
    main()
