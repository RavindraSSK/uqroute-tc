"""Bounded held-out collection on the pinned sequential Colab serving profiles."""

from __future__ import annotations

import argparse
import http.client
import math
import re
import signal
import socket
import subprocess
import sys
import time
import uuid
from importlib.metadata import version
from pathlib import Path

from tools.development_audits.full_development_scoring_v1 import score_full as evidence
from tools.development_audits.recovery_fallback_smoke_v1.ledger import json_once, local_caller
from tools.held_out_evaluation_v1.execution import (
    digest,
    dispatch,
    kaggle_t4_runtime,
    load_plan,
    replay,
)

ENDPOINT = "http://127.0.0.1:8000/v1"
MAX_REQUEST_LIMIT = 713
MAX_BUDGET_SECONDS = 7200
SAMPLING = {
    "qwen15b": (0.8, 20, 1.1),
    "llama3b": (0.9, 0, 1.0),
    "qwen7b": (0.8, 20, 1.05),
    "qwen14b_awq": (0.8, 20, 1.05),
}


def launch_args(model, generation, gpu, tensor_parallel_size=1):
    server = generation["server"]
    argv = [
        sys.executable,
        "-m",
        "vllm.entrypoints.openai.api_server",
        "--model",
        model["model_id"],
        "--revision",
        model["model_revision"],
        "--tokenizer-revision",
        model["tokenizer_revision"],
        "--dtype",
        model["dtype"],
        "--max-model-len",
        str(server["max_model_len"]),
        "--gpu-memory-utilization",
        str(server["gpu_memory_utilization"]),
        "--host",
        "127.0.0.1",
        "--port",
        "8000",
    ]
    if gpu == "T4":
        argv.extend(
            [
                "--attention-backend",
                "TRITON_ATTN",
                "--enforce-eager",
                "--max-num-seqs",
                "1",
                "--max-num-batched-tokens",
                "2048",
                "--enable-chunked-prefill",
            ]
        )
    if tensor_parallel_size > 1:
        argv.extend(
            [
                "--tensor-parallel-size",
                str(tensor_parallel_size),
                "--distributed-executor-backend",
                "mp",
                "--disable-custom-all-reduce",
            ]
        )
    return argv


def local_json(method, path, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", 8000, timeout=15)
    try:
        connection.request(
            method,
            path,
            None if body is None else evidence.canonical(body).encode(),
            {"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        raw = response.read()
        if response.status != 200:
            raise ValueError(f"Local serving preflight returned HTTP {response.status}")
        return evidence.loads(raw)
    finally:
        connection.close()


def local_tokens(rows, tokenizer, context_limit):
    tokens = {}
    for row in rows:
        body = row["request"]
        value = tokenizer.apply_chat_template(
            body["messages"], tokenize=True, add_generation_prompt=True, return_dict=False
        )
        if (
            not isinstance(value, list)
            or not value
            or any(type(token) is not int for token in value)
        ):
            raise ValueError("Unexpected local tokenizer result")
        if len(value) + body["max_tokens"] > context_limit:
            raise ValueError("Frozen context would overflow")
        tokens[row["case_key"]] = value
    return tokens


def compare_server_tokens(rows, tokens):
    for row in rows:
        body = row["request"]
        server = local_json(
            "POST",
            "/tokenize",
            {
                "model": body["model"],
                "messages": body["messages"],
                "add_generation_prompt": True,
                "add_special_tokens": False,
            },
        )
        if server["tokens"] != tokens[row["case_key"]]:
            raise ValueError("Server and pinned local tokenizer token sequences differ")


def probe_logprobs(model, body):
    payload = body | {
        "model": model["model_id"],
        "messages": [{"role": "user", "content": "Reply with Ready."}],
        "max_tokens": 8,
    }
    status, raw = local_caller(ENDPOINT)(payload, lambda: None)
    if status != 200:
        raise RuntimeError(f"Synthetic log-probability probe failed with HTTP {status}")
    tokens = evidence.loads(raw)["choices"][0]["logprobs"]["content"]
    if not tokens or any(
        not isinstance(token.get("bytes"), list)
        or not token.get("top_logprobs")
        or not math.isfinite(token["logprob"])
        for token in tokens
    ):
        raise ValueError("Synthetic response did not return required log-probability fields")


def run(args):
    manifest, rows, model, generation, protocol = load_plan(args.plan, args.manifest_sha256)
    target_gpu = protocol["accelerators"][manifest["model_key"]]
    ranks = 1
    if args.kaggle_t4_fp16:
        if args.runtime_provider != "kaggle":
            raise ValueError("The T4 FP16 amendment is for Kaggle")
        model, target_gpu, ranks, scope = kaggle_t4_runtime(
            manifest, args.manifest_sha256, model, protocol
        )
        manifest = manifest | {"scope": scope}
    return run_prepared(args, manifest, rows, model, generation, protocol, target_gpu, ranks)


def run_prepared(
    args, manifest, rows, model, generation, protocol, target_gpu, tensor_parallel_size=1
):
    if not rows:
        return {"status": "no_planned_requests", "new_attempts": 0}
    output = args.output.absolute()
    if any(p.is_symlink() for p in (output, *output.parents)):
        raise ValueError("Symlink ledger path")
    if output.exists():
        states = replay(output, rows, args.manifest_sha256)
        if list((output / "sessions").glob("*/review_required.json")):
            raise ValueError("Saved tokenizer or response evidence needs review before continuing")
        if all(status != "unattempted" for status, _, _ in states.values()):
            return {"status": "all_slots_occupied", "new_attempts": 0}
    if not args.quota.strip():
        raise ValueError("Enter the displayed quota or 'not displayed'")
    import torch
    from huggingface_hub import hf_hub_download
    from transformers import AutoTokenizer
    from vllm.entrypoints.openai.chat_completion.protocol import ChatCompletionRequest

    key = manifest["model_key"]
    if not torch.cuda.is_available() or torch.cuda.device_count() != tensor_parallel_size:
        raise RuntimeError(f"Expected {tensor_parallel_size} visible CUDA GPU(s)")
    devices = [torch.cuda.get_device_properties(i) for i in range(tensor_parallel_size)]
    capability = {"T4": (7, 5), "L4": (8, 9)}[target_gpu]
    if any(
        not re.search(rf"\b{target_gpu}\b", found.name) or (found.major, found.minor) != capability
        for found in devices
    ):
        raise RuntimeError(f"Select a {target_gpu} for model {key}")
    device = devices[0]
    installed = {name: version(name) for name in protocol["serving_dependencies"]}
    if installed != protocol["serving_dependencies"]:
        raise RuntimeError("Pinned serving dependencies differ")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    session_id = uuid.uuid4().hex
    session = output.parent / "runtime_sessions" / output.name / session_id
    if any(p.is_symlink() for p in session.parents):
        raise ValueError("Symlink runtime session path")
    session.mkdir(parents=True, exist_ok=False)
    first = rows[0]["request"]
    generation_path = Path(
        hf_hub_download(
            model["model_id"], "generation_config.json", revision=model["model_revision"]
        )
    )
    config_raw = generation_path.read_bytes()
    config = evidence.loads(config_raw)
    if model["role"] == "fallback":
        model_config = evidence.loads(
            Path(
                hf_hub_download(model["model_id"], "config.json", revision=model["model_revision"])
            ).read_bytes()
        )
        quant = model_config["quantization_config"]
        if quant.get("quant_method") != "awq" or quant.get("bits") != 4:
            raise ValueError("Pinned fallback is expected to be a four-bit AWQ checkpoint")
    params = ChatCompletionRequest(**first).to_sampling_params(
        max_tokens=first["max_tokens"], default_sampling_params=config
    )
    if (
        params.temperature != protocol["effective_temperature"]
        or (params.top_p, params.top_k, params.repetition_penalty) != SAMPLING[key]
        or params.n != 1
        or params.seed is not None
        or params.max_tokens != generation["max_tokens"]
    ):
        raise ValueError("Frozen sampling constructor differs from recorded development behavior")
    tokenizer = AutoTokenizer.from_pretrained(
        model["model_id"], revision=model["tokenizer_revision"]
    )
    tokens = local_tokens(rows, tokenizer, generation["server"]["max_model_len"])
    counts = {case_key: len(value) for case_key, value in tokens.items()}
    argv = launch_args(model, generation, target_gpu, tensor_parallel_size)
    runtime = {
        "gpu_name": device.name,
        "gpu_memory_mib": device.total_memory // 1024**2,
        "quota_note": args.quota,
        "runtime_provider": args.runtime_provider,
        "manifest_sha256": args.manifest_sha256,
        "model_settings": model,
        "launch_argv": argv,
        "serving_dependencies": installed,
        "torch": version("torch"),
        "python": sys.version,
        "model_generation_config_sha256": evidence.sha(config_raw),
        "effective_temperature": params.temperature,
        "top_p": params.top_p,
        "top_k": params.top_k,
        "repetition_penalty": params.repetition_penalty,
        "max_prompt_tokens": max(counts.values()),
        "local_token_sequences_sha256": digest(tokens),
    }
    if "scope" in manifest:
        runtime.update(scope=manifest["scope"], tensor_parallel_size=tensor_parallel_size)
    json_once(session / "runtime.json", runtime)
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", 8000)) == 0:
            raise RuntimeError("Port 8000 already has a running server")
    start = time.monotonic()
    with (session / "server.log").open("xb") as log:
        server = subprocess.Popen(
            argv, stdout=log, stderr=subprocess.STDOUT, start_new_session=True
        )
    try:
        print(f"Loading {key} on {device.name}; startup log is in {session}", flush=True)
        while True:
            if server.poll() is not None or time.monotonic() - start > 1200:
                raise RuntimeError("Pinned server failed or timed out during startup")
            try:
                found = local_json("GET", "/v1/models")
            except (OSError, TimeoutError):
                time.sleep(2)
                continue
            if {item["id"] for item in found["data"]} != {model["model_id"]}:
                raise ValueError("Unexpected model served on loopback")
            break
        compare_server_tokens(rows, tokens)
        probe_logprobs(model, first)
        json_once(session / "prompt_token_counts.json", counts)
        json_once(
            session / "preflight.json",
            {
                "requests": len(rows),
                "all_server_token_sequences_match": True,
                "synthetic_logprobs_valid": True,
                "max_prompt_tokens": max(counts.values()),
            },
        )
        if not args.collect:
            return {
                "status": "preflight_passed",
                "new_attempts": 0,
                "requests": len(rows),
                "max_prompt_tokens": max(counts.values()),
            }
        recovery = manifest.get("stage") in {"postfault_small", "postfault_fallback"}
        if recovery:
            print("Recovery preflight passed. Collecting unattempted requests.", flush=True)
        outcome = dispatch(
            output,
            rows,
            args.manifest_sha256,
            local_caller(ENDPOINT),
            limit=args.request_limit,
            budget_seconds=args.budget_seconds,
            prompt_tokens=counts,
            session_id=session_id,
            report_progress=recovery,
        )
        json_once(session / "result.json", outcome)
        return outcome
    finally:
        if server.poll() is None:
            import os

            os.killpg(server.pid, signal.SIGTERM)
            try:
                server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(server.pid, signal.SIGKILL)
                server.wait(timeout=10)
        json_once(
            session / "shutdown.json",
            {
                "server_returncode": server.poll(),
                "allocated_server_wall_seconds": time.monotonic() - start,
            },
        )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--plan", type=Path, required=True)
    cli.add_argument("--manifest-sha256", required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--quota", required=True)
    cli.add_argument("--runtime-provider", choices=("colab", "kaggle"), default="colab")
    cli.add_argument("--kaggle-t4-fp16", action="store_true")
    cli.add_argument("--collect", action="store_true")
    cli.add_argument("--request-limit", type=int, default=5)
    cli.add_argument("--budget-seconds", type=int, default=300)
    args = cli.parse_args()
    if (
        not 1 <= args.request_limit <= MAX_REQUEST_LIMIT
        or not 1 <= args.budget_seconds <= MAX_BUDGET_SECONDS
    ):
        cli.error(f"Choose 1–{MAX_REQUEST_LIMIT} requests and 1–{MAX_BUDGET_SECONDS} seconds")

    def stop(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    print(evidence.canonical(run(args)))


if __name__ == "__main__":
    main()
