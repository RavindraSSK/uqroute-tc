"""Score the saved three-model remaining recovery development cohorts."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import stat
import sys
from collections import Counter
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "qwen7b_full_development_scoring_v1"))

import score_qwen7b_full as scoring  # noqa: E402

QWEN7_SCORED_SHA = "53133fe7178792df43177208f2dfab95ccfe03c949139d5bab493e390f57ef05"
FALLBACK = "Qwen/Qwen2.5-14B-Instruct-AWQ"
ARCHIVES = {
    "llama3b": (
        "208690486b2f2f87cdc6f4c7283e7f621096d76b39099a9b33e69314d6674a46",
        828,
        "meta-llama/Llama-3.2-3B-Instruct",
    ),
    "qwen15b": (
        "cb1c7987c8efb56a71aaf1c25350a8f7b900a9d4861aa3ebfa66ee3b421541b6",
        720,
        "Qwen/Qwen2.5-1.5B-Instruct",
    ),
}
INDEX = "metadata/export_file_hashes.json"
RECORDS = "replay/records.json"
OBSERVATION = "local HTTP request write returned; server execution unconfirmed"
PREPARED = ("manifest.json", "pending_requests.json", "batch_inventory.json", "episodes.json")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(value):
    return sha(scoring.canonical(value).encode())


def read_json(archive, name):
    return scoring.loads(archive.read(name))


def index_rows(rows, key):
    indexed = {row[key]: row for row in rows}
    require(len(indexed) == len(rows), f"Duplicate identity in {key}")
    return indexed


def verify_archive(archive):
    index = read_json(archive, INDEX)
    entries = archive.infolist()
    require(
        len(entries) == len(index) + 1 and set(archive.namelist()) == set(index) | {INDEX},
        "Evidence inventory differs",
    )
    for entry in entries:
        name = PurePosixPath(entry.filename)
        require(
            not entry.is_dir()
            and not name.is_absolute()
            and name.as_posix() == entry.filename
            and ".." not in name.parts
            and not stat.S_ISLNK(entry.external_attr >> 16),
            "Unsafe archive member",
        )
    require(
        all(sha(archive.read(name)) == recorded for name, recorded in index.items()),
        "Evidence member fingerprint differs",
    )
    return len(index)


def committed_records(archive, count):
    summary = read_json(archive, "replay/summary.json")
    records = index_rows(read_json(archive, RECORDS), "request_id")
    require(
        len(records) == count == summary["saved_responses"] == summary["requests"]
        and summary["pending"] == summary["unknown_slots"] == summary["known_http_errors"] == 0
        and not summary["collection_writer_lock_present"]
        and not summary["abandoned_batch_locks"],
        "Incomplete saved response collection",
    )
    return records


def saved_response(archive, request, record, plan, runtimes):
    case = request["request_id"]
    require(
        record["request_id"] == case
        and record["stage"] == request["stage"]
        and record["episode_key"] == request["episode_key"]
        and record["context_messages_sha256"] == request["context_messages_sha256"]
        and record["ledger_state"] == "injected_response_saved"
        and record["transition_injected"] is True
        and record["http_status"] == 200,
        f"Unverified saved response for {case}",
    )
    batch = record["batch_index"]
    require(case in plan[batch]["request_ids"], "Unexpected request in saved batch")
    prefix = f"collection/batches/{batch:03d}"
    binding, gpu = runtimes[batch]
    slot = f"{prefix}/cases/{case}"
    intended = {
        name: request[name]
        for name in (
            "request_id",
            "episode_key",
            "stage",
            "request_sha256",
            "context_messages_sha256",
        )
    } | {"run_binding_sha256": digest(binding)}
    require(
        read_json(archive, f"{slot}/intent.json") == intended
        and read_json(archive, f"{slot}/submission.json")
        == intended | {"observation": OBSERVATION, "transition_injected": True},
        f"Submission binding differs for {case}",
    )
    raw = archive.read(f"{slot}/http_response.bin")
    meta = read_json(archive, f"{slot}/response_metadata.json")
    response = scoring.loads(raw)
    require(
        meta["body_sha256"] == sha(raw)
        and meta["request_id"] == case
        and meta["http_status"] == 200
        and meta["elapsed_seconds"] == record["elapsed_seconds"]
        and response["usage"] == record["usage"]
        and response["model"] == request["request"]["model"],
        f"Saved reply differs for {case}",
    )
    return response, gpu


def batch_runtimes(archive, plan, expected_model):
    result = {}
    for index, batch in enumerate(plan):
        binding = read_json(archive, f"collection/batches/{index:03d}/run_manifest.json")
        runtime_bytes = archive.read(f"attempts/{binding['attempt_id']}/metadata/runtime.json")
        runtime = scoring.loads(runtime_bytes)
        require(
            index == binding["batch_index"] == batch["batch_index"]
            and binding["runtime_attestation_sha256"] == sha(runtime_bytes)
            and runtime == binding["runtime_attestation"]
            and runtime["model_id"] == expected_model,
            "Batch runtime binding differs",
        )
        result[index] = (binding, runtime["gpu_name"])
    return result


def paired_request(small, fallback, episode, small_model):
    for request in (small, fallback):
        body = request["request"]
        require(
            request["episode_key"] == episode["episode_key"]
            and request["request_id"] == digest([episode["episode_key"], request["stage"]])
            and request["request_sha256"] == digest(body)
            and request["context_messages_sha256"]
            == digest(body["messages"])
            == episode["context_messages_sha256"],
            "Saved model request differs from its original fault context",
        )
    require(
        small["stage"] == "postfault_small"
        and fallback["stage"] == "postfault_fallback"
        and small["request"]["model"] == small_model
        and fallback["request"]["model"] == FALLBACK
        and small["request"] | {"model": FALLBACK} == fallback["request"]
        and episode["split"] == "development"
        and episode["population"] == "primary"
        and episode["injection_eligible"] is True,
        "Expected identical development fault prompts with different model identities",
    )


def score_cohort(model, path, refs, inventory, dependencies):
    expected_sha, count, small_model = ARCHIVES[model]
    raw = path.read_bytes()
    require(sha(raw) == expected_sha, f"Pinned {model} archive differs")
    workflow, frozen, parser, score = dependencies
    rows = []
    with ZipFile(io.BytesIO(raw)) as outer:
        outer_members = verify_archive(outer)
        parent_bytes = outer.read("parent/transfer.zip")
        source = read_json(outer, "collection/collection_manifest.json")
        require(sha(parent_bytes) == source["parent_archive_sha256"], "Parent archive differs")
        with ZipFile(io.BytesIO(parent_bytes)) as parent:
            parent_members = verify_archive(parent)
            require(
                all(
                    parent.read(f"prepared/{name}") == outer.read(f"prepared/{name}")
                    for name in PREPARED
                ),
                "Parent and fallback preparation differ",
            )
            small_records = committed_records(parent, count)
            fallback_records = committed_records(outer, count)
            plans = read_json(outer, "prepared/batch_inventory.json")
            episodes = index_rows(read_json(outer, "prepared/episodes.json"), "episode_key")
            requests = read_json(outer, "prepared/pending_requests.json")
            small_by_ep = index_rows(requests["postfault_small"], "episode_key")
            require(
                len(small_by_ep) == len(requests["postfault_fallback"]) == count
                and set(small_records) == {r["request_id"] for r in small_by_ep.values()}
                and set(fallback_records)
                == {r["request_id"] for r in requests["postfault_fallback"]},
                "Saved records and prepared request identities differ",
            )
            small_runtime = batch_runtimes(parent, plans["postfault_small"], small_model)
            fallback_runtime = batch_runtimes(outer, plans["postfault_fallback"], FALLBACK)
            for fallback in requests["postfault_fallback"]:
                ep = episodes[fallback["episode_key"]]
                small = small_by_ep[ep["episode_key"]]
                paired_request(small, fallback, ep, small_model)
                sr = small_records[small["request_id"]]
                fr = fallback_records[fallback["request_id"]]
                require(
                    fr["paired_small_request_id"] == small["request_id"]
                    and all(
                        ep[k] == sr[k] == fr[k]
                        for k in ("benchmark", "canonical_base_id", "fault_type")
                    ),
                    "Episode or parent identity differs",
                )
                sr_raw, sgpu = saved_response(
                    parent, small, sr, plans["postfault_small"], small_runtime
                )
                fr_raw, fgpu = saved_response(
                    outer, fallback, fr, plans["postfault_fallback"], fallback_runtime
                )
                key = ep["initial_case_key"]
                initial = {
                    "case_key": key,
                    "benchmark": ep["benchmark"],
                    "canonical_base_id": ep["canonical_base_id"],
                    "source_file": ep["source_file"],
                    "messages_sha256": ep["initial_messages_sha256"],
                }
                args = refs[key], inventory[key], parser, score, workflow, frozen
                s = scoring.score_case(initial, sr_raw, *args, sr["validation"])
                f = scoring.score_case(initial, fr_raw, *args, fr["validation"])
                require(s["panel"] == f["panel"], "Endpoint panel differs")
                rows.append(
                    {
                        "small_model": model,
                        "request_id": fr["request_id"],
                        "paired_small_request_id": sr["request_id"],
                        "episode_key": ep["episode_key"],
                        "canonical_base_id": ep["canonical_base_id"],
                        "benchmark": ep["benchmark"],
                        "fault_type": ep["fault_type"],
                        "panel": f["panel"],
                        "batch_index": fr["batch_index"],
                        "small_reference_match": s["official_score"]["correct"],
                        "fallback_reference_match": f["official_score"]["correct"],
                        "small_validation_status": sr["validation"]["status"],
                        "fallback_validation_status": fr["validation"]["status"],
                        "fallback_elapsed_seconds": fr["elapsed_seconds"],
                        "fallback_prompt_tokens": fr["usage"]["prompt_tokens"],
                        "fallback_completion_tokens": fr["usage"]["completion_tokens"],
                        "fallback_gpu": fgpu,
                        "small_gpu": sgpu,
                    }
                )
            proof = {
                "archive_sha256": expected_sha,
                "parent_archive_sha256": sha(parent_bytes),
                "verified_index_entries": outer_members,
                "verified_parent_index_entries": parent_members,
                "separate_smoke_pairs": source["reused_fallback_smoke_slots"],
                "no_injection_plans": sum(
                    ep["injection_eligible"] is False for ep in episodes.values()
                ),
            }
    require(len(index_rows(rows, "episode_key")) == count, "Unique paired case count differs")
    return rows, proof


def counts(rows):
    n = len(rows)
    small = sum(r["small_reference_match"] for r in rows)
    fallback = sum(r["fallback_reference_match"] for r in rows)
    gains = sum(not r["small_reference_match"] and r["fallback_reference_match"] for r in rows)
    losses = sum(r["small_reference_match"] and not r["fallback_reference_match"] for r in rows)
    require(fallback - small == gains - losses, "Inconsistent paired score transitions")
    return {
        "cases": n,
        "groups": len({r["canonical_base_id"] for r in rows}),
        "small_matches": small,
        "fallback_matches": fallback,
        "gains": gains,
        "losses": losses,
        "delta_percentage_points": 100 * (fallback - small) / n,
    }


def summarize(rows):
    panels = {}
    for name in sorted({r["panel"] for r in rows}):
        selected = [r for r in rows if r["panel"] == name]
        panels[name] = counts(selected) | {
            f"by_{key}": {
                value: counts([r for r in selected if r[key] == value])
                for value in sorted({r[key] for r in selected})
            }
            for key in ("benchmark", "fault_type")
        }
    return {
        "pairs": len(rows),
        "panels": panels,
        "small_gpu": sorted({r["small_gpu"] for r in rows}),
        "fallback_gpu": sorted({r["fallback_gpu"] for r in rows}),
        "fallback_validation": dict(Counter(r["fallback_validation_status"] for r in rows)),
    }


def shared_cases(cohorts):
    shared = {}
    for panel in sorted({r["panel"] for rows in cohorts.values() for r in rows}):
        by_model = {
            model: {
                (r["benchmark"], r["canonical_base_id"], r["fault_type"]): r
                for r in rows
                if r["panel"] == panel
            }
            for model, rows in cohorts.items()
        }
        for model, rows in cohorts.items():
            require(
                len(by_model[model]) == sum(r["panel"] == panel for r in rows),
                "Task and fault identities must be unique within a model",
            )
        overlap = sorted(set.intersection(*(set(rows) for rows in by_model.values())))
        require(bool(overlap), "Expected shared development task and fault identities")
        shared[panel] = {
            model: counts([rows[key] for key in overlap]) for model, rows in by_model.items()
        }
    return shared


def qwen7_results(path):
    raw = path.read_bytes()
    require(sha(raw) == QWEN7_SCORED_SHA, "Pinned Qwen 7B score archive differs")
    with ZipFile(io.BytesIO(raw)) as archive:
        summary = read_json(archive, "summary.json")
        rows = list(csv.DictReader(io.StringIO(archive.read("paired_results.csv").decode())))
    require(
        len(rows) == 834 and len(index_rows(rows, "episode_key")) == 834, "Qwen 7B count differs"
    )
    for row in rows:
        row["small_model"] = "qwen7b"
        row["small_gpu"] = "NVIDIA L4"
        for key in ("small_reference_match", "fallback_reference_match"):
            require(row[key] in {"True", "False"}, "Saved Qwen 7B score unavailable")
            row[key] = row[key] == "True"
    return rows, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "llama-archive",
        "qwen15-archive",
        "qwen7-scored",
        "bundle",
        "inventory",
        "output",
    ):
        parser.add_argument(f"--{name}", type=Path, required=True)
    opts = parser.parse_args()
    qwen7, baseline = qwen7_results(opts.qwen7_scored)
    provenance = baseline["provenance"]
    policy = scoring.policy()
    for path, key in (
        (opts.bundle / "attestation.json", "primary_development_export_sha256"),
        (opts.bundle / "references.jsonl", "development_reference_sha256"),
        (opts.inventory, "development_inventory_sha256"),
    ):
        require(
            sha(path.read_bytes()) == provenance[key], f"Verified development input differs: {path}"
        )
    rules = policy | {
        "attestation_sha256": provenance["primary_development_export_sha256"],
        "inventory_sha256": provenance["development_inventory_sha256"],
    }
    refs, inventory = scoring.development_inputs(opts.bundle, opts.inventory, rules, {})
    deps = scoring.load_dependencies(REPO, policy)
    llama, llama_source = score_cohort("llama3b", opts.llama_archive, refs, inventory, deps)
    qwen15, qwen15_source = score_cohort("qwen15b", opts.qwen15_archive, refs, inventory, deps)
    cohorts = {"llama3b": llama, "qwen15b": qwen15, "qwen7b": qwen7}
    result = {
        "scope": "Remaining primary development recovery episodes, benchmark reference scoring.",
        "new_pairs_scored": len(llama) + len(qwen15),
        "pairs_in_combined_table": sum(map(len, cohorts.values())),
        "models": {name: summarize(rows) for name, rows in cohorts.items()},
        "shared_task_fault_cases": shared_cases(cohorts),
        "shared_case_interpretation": (
            "Same benchmark task and fault type. Histories remain specific to each initial model."
        ),
        "provenance": {
            "llama3b": llama_source,
            "qwen15b": qwen15_source,
            "qwen7b_scoring_zip_sha256": QWEN7_SCORED_SHA,
            "benchmark_revision": provenance["benchmark_revision"],
            "reference_sha256": provenance["development_reference_sha256"],
            "inventory_sha256": provenance["development_inventory_sha256"],
            "evaluator_sha256": policy["scorer_sha256_lf"],
            "reference_source": "Rebuilt pinned development references, as used for Qwen 7B.",
            "held_out_cases_read": 0,
            "generation_requests_sent": 0,
        },
    }
    for name, p in baseline["scores"].items():
        new = result["models"]["qwen7b"]["panels"][name]
        require(
            (
                new["cases"],
                new["small_matches"],
                new["fallback_matches"],
                new["gains"],
                new["losses"],
            )
            == (p["pairs"], p["small_matches"], p["fallback_matches"], p["gains"], p["losses"]),
            "Integrated Qwen 7B scores differ",
        )
    with ZipFile(opts.output, "x") as archive:
        archive.writestr(
            ZipInfo("summary.json"),
            json.dumps(result, sort_keys=True, indent=2) + "\n",
            compress_type=ZIP_DEFLATED,
        )
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=list(llama[0]))
        writer.writeheader()
        writer.writerows(llama + qwen15 + qwen7)
        archive.writestr(
            ZipInfo("paired_results.csv"), buffer.getvalue(), compress_type=ZIP_DEFLATED
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
