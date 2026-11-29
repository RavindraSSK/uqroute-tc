"""Verify exported static ledgers and score finished model plans against frozen references."""

from __future__ import annotations

import argparse
import re
import stat
import tempfile
from collections import Counter
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

from tools.development_audits.full_development_scoring_v1 import score_full as evidence
from tools.development_audits.recovery_fallback_smoke_v1.ledger import json_once
from tools.held_out_evaluation_v1.execution import (
    digest,
    kaggle_t4_runtime,
    load_plan,
    read_json,
    replay,
)
from tools.held_out_evaluation_v1.plan import load_frozen
from tools.held_out_evaluation_v1.serve import SAMPLING, launch_args

INDEX = "export_file_hashes.json"


def extract_verified(archive, root, model_key, *, stage="static"):
    prefixes = (f"{stage}/{model_key}/", f"{stage}/runtime_sessions/{model_key}/")
    with ZipFile(archive) as exported:
        names = exported.namelist()
        index = evidence.loads(exported.read(INDEX))
        if len(names) != len(set(names)) or set(index) != set(names) - {INDEX}:
            raise ValueError("Export file index differs from the ZIP")
        for item in exported.infolist():
            name = item.filename
            if name == INDEX:
                continue
            path = PurePosixPath(name)
            if (
                not name.startswith(prefixes)
                or path.is_absolute()
                or ".." in path.parts
                or path.as_posix() != name
                or item.is_dir()
                or stat.S_ISLNK(item.external_attr >> 16)
            ):
                raise ValueError("Unexpected export path")
            raw = exported.read(item)
            if evidence.sha(raw) != index[name]:
                raise ValueError("Export file checksum differs")
            destination = root / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as file:
                file.write(raw)
    return len(index)


def verify_sessions(
    root,
    model_key,
    manifest_sha,
    model,
    generation,
    protocol,
    states,
    *,
    stage="static",
    gpu=None,
    tensor_parallel_size=1,
    scope=None,
):
    runtimes = root / stage / "runtime_sessions" / model_key
    gpu = protocol["accelerators"][model_key] if gpu is None else gpu
    counts_by_session = {}
    for case, (status, raw, metadata) in states.items():
        if status != "returned":
            continue
        session_id = metadata["session_id"]
        if not re.fullmatch(r"[0-9a-f]{32}", session_id):
            raise ValueError("Response has an invalid runtime session ID")
        if session_id not in counts_by_session:
            path = runtimes / session_id
            rv = read_json(path / "runtime.json")
            pf = read_json(path / "preflight.json")
            counts = read_json(path / "prompt_token_counts.json")
            if (
                rv["manifest_sha256"] != manifest_sha
                or rv["model_settings"] != model
                or not re.search(rf"\b{gpu}\b", rv["gpu_name"])
                or rv["serving_dependencies"] != protocol["serving_dependencies"]
                or rv["effective_temperature"] != protocol["effective_temperature"]
                or (rv["top_p"], rv["top_k"], rv["repetition_penalty"]) != SAMPLING[model_key]
                or rv["launch_argv"][1:]
                != launch_args(model, generation, gpu, tensor_parallel_size)[1:]
                or (
                    scope is not None
                    and (
                        rv.get("scope") != scope
                        or rv.get("tensor_parallel_size") != tensor_parallel_size
                        or rv.get("runtime_provider") != "kaggle"
                    )
                )
                or counts.keys() != states.keys()
                or any(type(n) is not int or n < 1 for n in counts.values())
                or max(counts.values()) + generation["max_tokens"]
                > generation["server"]["max_model_len"]
                or pf
                != {
                    "all_server_token_sequences_match": True,
                    "max_prompt_tokens": max(counts.values()),
                    "requests": len(states),
                    "synthetic_logprobs_valid": True,
                }
            ):
                raise ValueError("Exported runtime or tokenizer preflight differs from the plan")
            counts_by_session[session_id] = counts
        response = evidence.loads(raw)
        if (
            response["model"] != model["model_id"]
            or response["usage"]["prompt_tokens"] != counts_by_session[session_id][case]
        ):
            raise ValueError("Saved response differs from the verified model or prompt length")
    return len(counts_by_session)


def verify_plan_sessions(
    root, manifest, sha, model, generation, protocol, states, *, kaggle_t4_fp16=False
):
    profile = {"stage": manifest["stage"]}
    if kaggle_t4_fp16:
        model, gpu, ranks, scope = kaggle_t4_runtime(manifest, sha, model, protocol)
        profile.update(gpu=gpu, tensor_parallel_size=ranks, scope=scope)
    return verify_sessions(
        root, manifest["model_key"], sha, model, generation, protocol, states, **profile
    )


def score_row(row, reference, state, workflow, frozen, parser, scorer):
    status, raw, metadata = state
    base = {k: row[k] for k in ("case_key", "canonical_base_id", "benchmark", "source_file")}
    base["condition"] = "clean" if row["source_file"] == "clean.jsonl" else "perturbed"
    base["panel"] = (
        "tooleyes_relevance" if row["benchmark"] == "tooleyes" else "official_reference_compliance"
    )
    base.update(
        outcome=status, official_score=None, mean_token_nll=None, canonical_call_usable=False
    )
    if metadata is not None:
        base["request_elapsed_seconds"] = metadata["elapsed_seconds"]
    if status != "returned":
        return base
    response = evidence.loads(raw)
    result = workflow.evaluate(response, row["benchmark"], frozen)
    base.update(
        evidence_status=result["status"],
        parser_status=result.get("parser_status"),
        usage=response.get("usage"),
        uncertainty_unavailable_reason=result["whole_output_unavailable"],
    )
    scores = result["whole_output_scores"]
    if scores is not None:
        base["mean_token_nll"] = scores["mean_token_nll"]
    base["canonical_call_usable"] = result.get("parser_status") == "calls" and bool(
        result.get("parsed_calls_json_view")
    )
    if result["status"] == "malformed_response":
        return base
    calls = parser(response["choices"][0]["message"]["content"], row["benchmark"])
    base["official_score"] = scorer(
        {
            "benchmark": row["benchmark"],
            "eval_config": reference["eval_config"],
            "golden_answers": reference["golden_answers"],
            "prediction": {"tool_calls": calls},
        }
    )
    return base


def score_completed(plans, preparation, rows, states):
    config, approved_sha, _, _, _, workflow, frozen, parser, scorer = load_frozen()
    if preparation["protocol_sha256"] != approved_sha or config["population"] != "primary_test":
        raise ValueError("Scoring plan belongs to a different protocol")
    cpu = plans / "cpu_scoring"
    sidecars = {
        k: evidence.unique_index(
            evidence.loads(
                evidence.checked(cpu / k, preparation["cpu_scoring_files_sha256"][k], {})
            )
        )
        for k in ("inventory.json", "references.json")
    }
    inventory, references = sidecars["inventory.json"], sidecars["references.json"]
    keys = {row["case_key"] for row in rows}
    if references.keys() != inventory.keys() or keys != {
        case for case, record in inventory.items() if record["construction_status"] == "candidate"
    }:
        raise ValueError("Construction and reference coverage differs from the approved plan")
    for case, record in inventory.items():
        if (
            record["split"] != "test"
            or record["population"] != "primary"
            or digest(references[case]) != record["reference_sha256"]
        ):
            raise ValueError("Unapproved held-out reference lineage")
    approved = []
    for row in rows:
        case = row["case_key"]
        meta = inventory[case]
        for field in ("canonical_base_id", "benchmark", "source_file", "messages_sha256"):
            if meta[field] != row[field]:
                raise ValueError("Frozen request and scoring inventory differ")
        audit = meta["reference_audit"]
        if audit["changes_official_labels"] is not False or audit["excluded"] is not False:
            raise ValueError("Reference audit changed scoring scope")
        approved.append(
            score_row(row, references[case], states[case], workflow, frozen, parser, scorer)
        )
    for case in sorted(inventory.keys() - keys):
        approved.append(
            score_row(
                inventory[case],
                references[case],
                ("construction_blocked", None, None),
                workflow,
                frozen,
                parser,
                scorer,
            )
        )
    return approved


def process(plans, model_key, archive, output, *, kaggle_t4_fp16=False):
    preparation = read_json(plans / "preparation_summary.json")
    manifest_sha = preparation["static_plan_sha256"][model_key]
    manifest, rows, model, generation, protocol = load_plan(
        plans / "static" / model_key, manifest_sha
    )
    if manifest["stage"] != "static" or manifest["model_key"] != model_key:
        raise ValueError("Expected the requested static plan")
    with tempfile.TemporaryDirectory(prefix="heldout-static-") as staged:
        root = Path(staged)
        files = extract_verified(archive, root, model_key)
        states = replay(root / "static" / model_key, rows, manifest_sha)
        counts = dict(Counter(status for status, _, _ in states.values()))
        verified_sessions = verify_plan_sessions(
            root, manifest, manifest_sha, model, generation, protocol, states,
            kaggle_t4_fp16=kaggle_t4_fp16,
        )
    summary = {
        "model": model_key,
        "manifest_sha256": manifest_sha,
        "verified_files": files,
        "verified_response_sessions": verified_sessions,
        "request_counts": counts,
    }
    if output is not None:
        if counts.get("unattempted", 0):
            raise ValueError("Complete the model's static ledger before scoring")
        output.parent.mkdir(parents=True, exist_ok=True)
        results = score_completed(plans, preparation, rows, states)
        json_once(output, summary | {"rows": results})
        summary["scored_rows"] = len(results)
    return summary


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--plans", type=Path, required=True)
    cli.add_argument("--model", required=True)
    cli.add_argument("--archive", type=Path, required=True)
    cli.add_argument("--output", type=Path, help="Score only when every request slot is occupied")
    cli.add_argument("--kaggle-t4-fp16", action="store_true")
    args = cli.parse_args()
    print(evidence.canonical(process(
        args.plans, args.model, args.archive, args.output, kaggle_t4_fp16=args.kaggle_t4_fp16
    )))


if __name__ == "__main__":
    main()
