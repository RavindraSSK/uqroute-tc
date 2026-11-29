"""Run only the distinct, hash-bound T4 FP16 development portability pilot."""

from __future__ import annotations

import argparse
import signal
from pathlib import Path

from tools.development_audits.full_development_scoring_v1 import score_full as evidence
from tools.held_out_evaluation_v1.execution import digest, read_json
from tools.held_out_evaluation_v1.plan import FREEZE, REPO
from tools.held_out_evaluation_v1.serve import run_prepared

SCOPE = "paired-development-fp16-portability-pilot"
MODEL_KEYS = ("qwen15b", "llama3b", "qwen7b")
PILOT_SIZE = 30


def load_pilot(folder, expected_sha):
    manifest = evidence.loads(evidence.checked(folder / "manifest.json", expected_sha, {}))
    rows = read_json(folder / "requests.json")
    key = manifest["model_key"]
    protocol = read_json(FREEZE)
    task_bytes = evidence.checked(
        REPO / "docs/config/task1_single_sample_v1.json",
        "a9a3a8a6309c943759b0cbb412f07ed51a0dfa0d149751f13dc20bde66deb179",
        {},
    )
    task = evidence.loads(task_bytes)
    models = dict(zip(MODEL_KEYS, (m for m in task["models"] if m["role"] == "small"), strict=True))
    model = models[key]
    generation = task["single_sample"]
    if (
        manifest["scope"] != SCOPE
        or manifest["approved_held_out_protocol_sha256"] != evidence.sha(evidence.regular(FREEZE))
        or digest(rows) != manifest["requests_sha256"]
        or len(rows) != PILOT_SIZE
        or len({row["case_key"] for row in rows}) != PILOT_SIZE
    ):
        raise ValueError("Expected a paired 30-row development pilot plan")
    for row in rows:
        body = row["request"]
        messages = body["messages"]
        expected = {
            "model": model["model_id"],
            "messages": messages,
            "temperature": generation["temperature"],
            "max_tokens": generation["max_tokens"],
            "logprobs": generation["logprobs"],
            "top_logprobs": generation["top_logprobs"],
            "stream": False,
        }
        if (
            body != expected
            or digest(body) != row["request_sha256"]
            or digest(messages) != row["messages_sha256"]
            or [m["role"] for m in messages] != ["system", "user"]
        ):
            raise ValueError("Development request differs from the frozen generation body")
    return manifest, rows, model | {"dtype": "float16"}, generation, protocol


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--plan", type=Path, required=True)
    cli.add_argument("--manifest-sha256", required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--request-limit", type=int, default=5)
    cli.add_argument("--budget-seconds", type=int, default=1200)
    args = cli.parse_args()
    if not 1 <= args.request_limit <= PILOT_SIZE or not 1 <= args.budget_seconds <= 3600:
        cli.error("Use 1–30 pilot requests and up to 3600 seconds of inference")
    args.collect = True
    args.runtime_provider = "kaggle"
    args.quota = "development portability pilot"
    manifest, rows, model, generation, protocol = load_pilot(args.plan, args.manifest_sha256)
    tp = 2 if manifest["model_key"] == "qwen7b" else 1

    def stop(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    print(
        evidence.canonical(
            run_prepared(args, manifest, rows, model, generation, protocol, "T4", tp)
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
