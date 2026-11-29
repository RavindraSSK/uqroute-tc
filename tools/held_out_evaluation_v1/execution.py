"""Read a hash-bound held-out plan and preserve one durable slot per submission."""

from __future__ import annotations

import math
import time
from collections import Counter

from tools.development_audits.full_development_scoring_v1 import score_full as evidence
from tools.development_audits.recovery_fallback_smoke_v1.ledger import json_once, write_once
from tools.held_out_evaluation_v1.plan import FREEZE, REPO

STAGES = {"static", "postfault_small", "postfault_fallback"}
KAGGLE_T4_AMENDMENT = "docs/config/held_out_static_kaggle_t4_fp16_v1.json"
KAGGLE_T4_RECOVERY_AMENDMENT = "docs/config/held_out_recovery_kaggle_t4_fp16_v1.json"


def digest(value):
    return evidence.sha(evidence.canonical(value).encode())


def read_json(path):
    return evidence.loads(evidence.regular(path))


def kaggle_t4_runtime(manifest, manifest_sha, model, protocol):
    stage = manifest["stage"]
    model_key = manifest["model_key"]
    recovery = stage == "postfault_small"
    amendment_path = KAGGLE_T4_RECOVERY_AMENDMENT if recovery else KAGGLE_T4_AMENDMENT
    amendment = read_json(REPO / amendment_path)
    ranks = amendment["tensor_parallel_sizes"].get(model_key)
    if (
        amendment["status"] != "approved"
        or amendment["runtime_provider"] != "kaggle"
        or amendment["base_protocol_sha256"] != manifest["protocol_sha256"]
        or amendment["static_operating_points_sha256"] != protocol["static_operating_points_sha256"]
        or stage != amendment["stage"]
        or (recovery and amendment["manifest_sha256"].get(model_key) != manifest_sha)
        or model["role"] != "small"
        or ranks is None
    ):
        raise ValueError("The approved Kaggle T4 amendment does not cover this plan")
    return model | {"dtype": amendment["dtype"]}, amendment["gpu"], ranks, amendment["version"]


def load_plan(folder, expected_sha):
    approval = evidence.regular(FREEZE)
    config = evidence.loads(approval)
    task_path = REPO / "docs/config/task1_single_sample_v1.json"
    task = evidence.loads(
        evidence.checked(
            task_path, "a9a3a8a6309c943759b0cbb412f07ed51a0dfa0d149751f13dc20bde66deb179", {}
        )
    )
    models = dict(zip(("qwen15b", "llama3b", "qwen7b", "qwen14b_awq"), task["models"], strict=True))
    manifest = evidence.loads(evidence.checked(folder / "manifest.json", expected_sha, {}))
    rows = read_json(folder / "requests.json")
    stage = manifest["stage"]
    model_key = manifest["model_key"]
    model = models[model_key]
    generation = task["single_sample"]
    if (
        config["status"] != "approved"
        or config["automatic_retries"] != 0
        or manifest["protocol_sha256"] != evidence.sha(approval)
        or stage not in STAGES
        or len(rows) != manifest["request_count"]
        or digest(rows) != manifest["requests_sha256"]
        or (stage == "postfault_small" and model["role"] != "small")
        or (stage == "postfault_fallback" and model["role"] != "fallback")
        or (stage == "static" and manifest["parent_sha256"] is not None)
        or (stage != "static" and not isinstance(manifest["parent_sha256"], str))
    ):
        raise ValueError("Unapproved stage, model or request set")
    roles = ["system", "user"] if stage == "static" else ["system", "user", "assistant", "user"]
    expected_fields = {
        "case_key",
        "canonical_base_id",
        "benchmark",
        "source_file",
        "messages_sha256",
        "tools_sha256",
        "request_sha256",
        "request",
    }
    if stage != "static":
        expected_fields |= {"episode_key", "initial_case_key"}
    keys = set()
    for row in rows:
        body = row["request"]
        messages = body["messages"]
        expected_body = {
            "model": model["model_id"],
            "messages": messages,
            "temperature": generation["temperature"],
            "max_tokens": generation["max_tokens"],
            "logprobs": generation["logprobs"],
            "top_logprobs": generation["top_logprobs"],
            "stream": False,
        }
        if (
            row.keys() != expected_fields
            or row["case_key"] in keys
            or body != expected_body
            or [m["role"] for m in messages] != roles
            or any(
                m.keys() != {"role", "content"} or not isinstance(m["content"], str)
                for m in messages
            )
            or digest(messages) != row["messages_sha256"]
            or digest(body) != row["request_sha256"]
        ):
            raise ValueError("Frozen request or message boundary differs")
        keys.add(row["case_key"])
    return manifest, rows, model, generation, config


def slot(root, row):
    return root / "cases" / evidence.sha(row["case_key"].encode())


def intent_for(row, manifest_sha):
    return {
        "case_key": row["case_key"],
        "request_sha256": row["request_sha256"],
        "manifest_sha256": manifest_sha,
    }


def inspect_slot(path, intent):
    if not path.exists() and not path.is_symlink():
        return "unattempted", None, None
    allowed = {
        "intent.json",
        "submission.json",
        "http_response.bin",
        "response_metadata.json",
        "transport_error.json",
    }
    if (
        path.is_symlink()
        or not path.is_dir()
        or any(p.is_symlink() or not p.is_file() or p.name not in allowed for p in path.iterdir())
    ):
        raise ValueError("Unexpected contents in an occupied slot")
    if read_json(path / "intent.json") != intent:
        raise ValueError("Saved intent does not identify this request")
    submission = path / "submission.json"
    body_path = path / "http_response.bin"
    meta_path = path / "response_metadata.json"
    if not submission.is_file():
        if body_path.exists() or meta_path.exists():
            raise ValueError("Response without submission evidence")
        return "submission_unknown", None, None
    if read_json(submission) != intent:
        raise ValueError("Submission does not identify this request")
    if not body_path.is_file() or not meta_path.is_file():
        return "response_unknown", None, None
    if (path / "transport_error.json").exists():
        raise ValueError("Conflicting transport evidence")
    raw = evidence.regular(body_path)
    metadata = read_json(meta_path)
    if (
        metadata["body_sha256"] != evidence.sha(raw)
        or type(metadata["http_status"]) is not int
        or not 100 <= metadata["http_status"] <= 599
        or type(metadata["elapsed_seconds"]) not in (int, float)
        or not math.isfinite(metadata["elapsed_seconds"])
        or metadata["elapsed_seconds"] < 0
    ):
        raise ValueError("Saved response metadata differs")
    status = "returned" if metadata["http_status"] == 200 else "http_error"
    return status, raw, metadata


def replay(root, rows, manifest_sha, *, writing=False):
    if not root.is_dir() or root.is_symlink() or any(p.is_symlink() for p in root.parents):
        raise ValueError("Regular ledger directory required")
    if (root / ".writer.lock").exists() and not writing:
        raise ValueError("Ledger has an active or abandoned writer lock")
    if read_json(root / "binding.json") != {"manifest_sha256": manifest_sha}:
        raise ValueError("Ledger belongs to a different approved plan")
    if any(
        p.is_symlink() or p.name not in {"binding.json", "cases", "sessions", ".writer.lock"}
        for p in root.iterdir()
    ):
        raise ValueError("Unexpected ledger entry")
    case_root = root / "cases"
    expected = {slot(root, row).name for row in rows}
    if case_root.exists() and (
        not case_root.is_dir() or any(p.name not in expected for p in case_root.iterdir())
    ):
        raise ValueError("Ledger contains an unplanned slot")
    return {
        row["case_key"]: inspect_slot(slot(root, row), intent_for(row, manifest_sha))
        for row in rows
    }


def dispatch(
    root, rows, manifest_sha, caller, *, limit, budget_seconds, prompt_tokens, session_id,
    report_progress=False,
):
    """One bounded run. Occupied slots are never dispatched again."""
    if (
        type(limit) is not int
        or limit < 1
        or not math.isfinite(budget_seconds)
        or budget_seconds <= 0
    ):
        raise ValueError("Positive request limit and wall-time budget required")
    if any(p.is_symlink() for p in (root, *root.parents)):
        raise ValueError("Symlink ledger path")
    started = time.monotonic()
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".writer.lock"
    write_once(lock, b"single writer; review interrupted sessions before resume\n")
    try:
        binding = root / "binding.json"
        if not binding.exists():
            if set(root.iterdir()) != {lock}:
                raise ValueError("Occupied ledger without a binding")
            json_once(binding, {"manifest_sha256": manifest_sha})
        states = replay(root, rows, manifest_sha, writing=True)
        if set(prompt_tokens) != states.keys():
            raise ValueError("Complete tokenizer preflight required before any dispatch")
        attempted = 0
        for row in rows:
            key = row["case_key"]
            if states[key][0] != "unattempted":
                continue
            if attempted >= limit or time.monotonic() - started >= budget_seconds:
                break
            path = slot(root, row)
            intent = intent_for(row, manifest_sha)
            json_once(path / "intent.json", intent)
            attempted += 1
            sent_at = time.monotonic()
            try:
                http_status, raw = caller(
                    row["request"],
                    lambda path=path, intent=intent: json_once(path / "submission.json", intent),
                )
            except Exception as exc:
                json_once(
                    path / "transport_error.json",
                    {
                        "exception_type": type(exc).__name__,
                        "session_id": session_id,
                        "elapsed_seconds": time.monotonic() - sent_at,
                    },
                )
                break
            if not (path / "submission.json").is_file() or not isinstance(raw, bytes):
                raise ValueError("Transport must record submission before returning a response")
            write_once(path / "http_response.bin", raw)
            latency = time.monotonic() - sent_at
            json_once(
                path / "response_metadata.json",
                {
                    "http_status": http_status,
                    "body_sha256": evidence.sha(raw),
                    "elapsed_seconds": latency,
                    "session_id": session_id,
                },
            )
            if http_status != 200:
                break
            response = evidence.loads(raw)
            if response.get("usage", {}).get("prompt_tokens") != prompt_tokens[key]:
                json_once(
                    root / "sessions" / session_id / "review_required.json",
                    {
                        "reason": "returned_prompt_token_count_differs",
                        "status": "blocked_pending_review",
                    },
                )
                raise ValueError("Returned prompt token count differs from verified tokenizer")
            if report_progress and attempted % 25 == 0:
                print(f"Saved {attempted} new responses in this batch.", flush=True)
        final = replay(root, rows, manifest_sha, writing=True)
        return {
            "new_attempts": attempted,
            "ledger_status_counts": dict(Counter(status for status, _, _ in final.values())),
        }
    finally:
        lock.unlink()
