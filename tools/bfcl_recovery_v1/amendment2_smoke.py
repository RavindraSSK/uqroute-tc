"""Run and checkpoint serving probes for a preregistered model profile."""

import argparse
import json
import os
import signal
import subprocess
import threading
import time
from datetime import datetime, timezone
from functools import partial
from importlib.metadata import version
from math import ceil, isfinite
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

from tools.held_out_evaluation_v1.serve import launch_args
from uqroute_tc.inference.pilot import _atomic_json, token_evidence

from .amendment2_catalog import development_ids, validate_catalog
from .client import SYSTEM, tool_action
from .messages import request_messages
from .run import ROOT, read
from .simulator import PHASES, RECOVERABLE, canonical, digest

MODELS = {
    "qwen8b": ("Qwen/Qwen3-8B", "b968826d9c46dd6066d109eabc6255188de91218", ("T4", "A10")),
    "qwen32b": ("Qwen/Qwen3-32B-AWQ", "0499c3ac83fdef8810b907a23894ba91e95eddd8", ("T4", "A100")),
    "qwen14b": ("Qwen/Qwen3-14B-AWQ", "31c69efc29464b6bb0aee1398b5a7b50a99340c3", ("T4",)),
    "llama8b": ("meta-llama/Llama-3.1-8B-Instruct", "0e9e39f249a16976918f6564b8830bc894c89659", ("T4", "A10")),
    "gemma27b": ("google/gemma-3-27b-it", "005ad3404e59d6023443cb575daa05336842228a", ("A100",)),
    "gemma12b": ("google/gemma-3-12b-it", "96b6f1eccf38110c56df3a15bffe176da04bfd80", ("T4",)),
    # Amendment 7: stronger fallback for Pair A's small model, Modal A100-80GB only.
    "qwen72b": ("Qwen/Qwen2.5-72B-Instruct-AWQ", "698703eae6604af048a3d2f509995dc302088217", ("A100",)),
}
ENGINE = "0.30.0"
MODAL_GPU = "A100-80GB"
DEVELOPMENT_CATALOG_SHA256 = "72737945324ba36a79f905a59aae9ddbf706f2ca2317e9d4a170fbe882e30ca4"
SAMPLING = {
    "temperature": 0.01, "top_p": 0.8, "top_k": 20, "repetition_penalty": 1.05,
    "seed": 42, "max_tokens": 256, "logprobs": True, "top_logprobs": 5,
}
KAGGLE_SESSION_SECONDS = 12 * 60 * 60
REGISTERED_ARMS = {
    "A.BFCL.original": ("A", "bfcl", "original"),
    "A.BFCL.structured": ("A", "bfcl", "structured"),
    "A.ToolMisuseBench.original": ("A", "toolmisusebench", "original"),
    "B.BFCL.original": ("B", "bfcl", "original"),
}
SYNTHETIC = [
    {"role": "system", "content": SYSTEM},
    {"role": "user", "content": 'Tool: ping, no arguments. Return {"name":"ping","parameters":{}}.'},
]


def profile_for(model, gpu):
    model_id, revision, allowed = MODELS[model]
    # Amendment 4 uses the existing A100 settings where available and preserves
    # the registered revision and dtype for roles newly served on A100.
    if gpu not in allowed and gpu != MODAL_GPU:
        raise ValueError(f"{model} is not registered on {gpu}")
    return {
        "model_id": model_id, "model_revision": revision, "tokenizer_revision": revision,
        "dtype": "bfloat16" if model == "gemma27b" else "float16",
        **({"merge_consecutive_roles": True} if model in {"gemma27b", "gemma12b"} else {}),
    }


def check_access(model):
    from huggingface_hub import HfApi, get_hf_file_metadata, hf_hub_url

    model_id, revision, _ = MODELS[model]
    if model.startswith("qwen"):
        HfApi().model_info(model_id, revision=revision, token=False)
        return
    token = os.environ.get("HF_TOKEN")
    if not token:
        raise ValueError("Set HF_TOKEN to check gated checkpoint access.")
    files = HfApi().list_repo_files(model_id, revision=revision, token=token)
    shard = next((name for name in sorted(files) if name.endswith(".safetensors")), None)
    if shard is None:
        raise ValueError("No weight shard listed at the pinned revision.")
    for name in ("tokenizer.json", shard):
        get_hf_file_metadata(hf_hub_url(model_id, name, revision=revision), token=token)


def longest(rows, tokenize):
    best = None
    for row in sorted(rows, key=lambda item: (item["case_id"], item["prompt_id"])):
        count = tokenize(row["messages"])
        if type(count) is not int or count < 1:
            raise ValueError("Invalid rendered prompt token count.")
        if best is None or count > best[0]:
            best = (count, row)
    return best


def request(port, endpoint, payload=None, timeout=180):
    data = None if payload is None else json.dumps(payload).encode()
    query = Request(f"http://127.0.0.1:{port}{endpoint}", data=data,
                    headers={"Content-Type": "application/json"})
    with urlopen(query, timeout=timeout) as response:
        return json.load(response)


def gpu_report(fields):
    output = subprocess.check_output(
        ["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits"], text=True)
    return [tuple(field.strip() for field in row.split(",")) for row in output.splitlines()]


def check_hardware(model, gpu, hardware):
    gpu_name = "A100" if gpu == MODAL_GPU else gpu
    requires_80gb = gpu == MODAL_GPU or model == "gemma27b"
    if len(hardware) != (2 if gpu == "T4" else 1) or any(
            gpu_name not in name or (requires_80gb and int(memory) < 75000)
            for name, memory, _ in hardware):
        raise ValueError(f"Visible GPUs do not match the registered {model}/{gpu} profile.")
    if gpu == "A10":
        name, memory, _ = hardware[0]
        if name.replace(" ", "-") != "NVIDIA-A10" or int(memory) < 22000:
            raise ValueError("Amendment 3 requires one NVIDIA A10 24 GB, excluding A10G.")


def check_runtime(model, gpu):
    hardware = gpu_report("name,memory.total,driver_version")
    check_hardware(model, gpu, hardware)
    if version("vllm") != ENGINE:
        raise ValueError(f"Use vLLM {ENGINE}.")
    return hardware


def probe(send, fields, messages, strict):
    peak = [int(row[0]) for row in gpu_report("memory.used")]
    stop = threading.Event()
    sampling_errors = []

    def sample():
        try:
            while not stop.wait(0.2):
                for i, (used,) in enumerate(gpu_report("memory.used")):
                    peak[i] = max(peak[i], int(used))
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            sampling_errors.append(type(error).__name__)

    sampler = threading.Thread(target=sample)
    sampler.start()
    started = time.monotonic()
    try:
        reply = send("/v1/chat/completions", fields | {"messages": messages})
    finally:
        elapsed = time.monotonic() - started
        stop.set()
        sampler.join()
    for i, (used,) in enumerate(gpu_report("memory.used")):
        peak[i] = max(peak[i], int(used))
    choice, = reply["choices"]
    evidence = token_evidence(choice)
    content = (choice.get("message") or {}).get("content") or ""
    token_rows = (choice.get("logprobs") or {}).get("content") or []
    finite_logprobs = all(
        isinstance(t.get("logprob"), (int, float)) and isfinite(t["logprob"])
        for token in token_rows for t in (token, *(token.get("top_logprobs") or []))
    )
    parsed = tool_action(choice) is not None
    generated = reply["usage"]["completion_tokens"]
    report = {
        "status": "pass" if evidence["valid"] and not sampling_errors and (
            not strict or (content.strip() and parsed and finite_logprobs)) else "fail",
        "alignment_valid": evidence["valid"], "alignment_reason": evidence["reason"],
        "parsed": parsed, "nonempty": bool(content.strip()), "finite_logprobs": finite_logprobs,
        "generated_tokens": generated, "wall_seconds": elapsed,
        "generated_tokens_per_second": generated / elapsed, "peak_sampled_gpu_memory_mib": peak,
        "sampling_errors": sampling_errors,
        "content_preview": content[:300],
    }
    if not evidence["valid"]:
        report["last_tokens"] = [token.get("token") for token in token_rows[-3:]]
    return report


def registered_request_plan(model, catalog):
    pair = "B" if model.startswith(("llama", "gemma")) else "A"
    small = model in {"qwen8b", "llama8b"}
    panel = read(ROOT / "config/bfcl_multiturn_panel_v1.json")["split"]
    bfcl_cases = len(panel["frozen_development_case_ids"]) * len(PHASES) + len(
        panel["frozen_evaluation_case_ids"])
    toolmisuse_development = len(development_ids()["toolmisusebench"])
    toolmisuse_evaluation = 120  # Registered panel size; evaluation prompts are not read.
    continuation_counts = {}
    for row in catalog["bfcl"]:
        if "/continuation/" in row["prompt_id"]:
            case = row["case_id"]
            continuation_counts[case] = continuation_counts.get(case, 0) + 1
    continuation_allowance = max(continuation_counts.values(), default=0)
    arms = {}
    for name, (arm_pair, benchmark, _) in REGISTERED_ARMS.items():
        if arm_pair != pair:
            continue
        if benchmark == "bfcl":
            arms[name] = bfcl_cases * (len(RECOVERABLE) * 2 + (continuation_allowance if small else 0))
        elif small:
            arms[name] = 2 * (toolmisuse_development + toolmisuse_evaluation)
        else:
            arms[name] = toolmisuse_evaluation
    return {"arm_requests": arms, "shared_bfcl_initial_requests": bfcl_cases if small else 0}


def count_requests(plan, retained_arms):
    counts = {arm: n for arm, n in plan["arm_requests"].items() if arm in retained_arms}
    shared = plan["shared_bfcl_initial_requests"] if any(".BFCL." in arm for arm in counts) else 0
    return sum(counts.values()) + shared


def registered_requests(model, catalog):
    return count_requests(registered_request_plan(model, catalog), REGISTERED_ARMS)


def project_seconds(startup, runtime, gpu):
    sessions = max(1, ceil(runtime / KAGGLE_SESSION_SECONDS)) if gpu == "T4" else 1
    return runtime + startup * sessions


def projected_seconds_for(probes, count, startup, gpu, *, rule="registered_v4"):
    """Project serving time from saved probe durations and the registered request count."""
    if rule == "registered_v4":
        timings = probes.values()
    elif rule == "v6":
        timings = (probes[name] for name in ("bfcl", "toolmisusebench"))
    else:
        raise ValueError(f"Unknown quota projection rule: {rule}")
    runtime = max(probe["wall_seconds"] for probe in timings) * count
    return project_seconds(startup, runtime, gpu)


def apply_quota(saved, count, gpu, elapsed):
    saved["projected_seconds"] = projected_seconds_for(
        saved["probes"], count, saved["startup_seconds"], gpu,
    )
    attempt = saved["attempts"][-1]
    attempt["elapsed_seconds"] = elapsed
    attempt["projected_remaining_seconds"] = saved["projected_seconds"]
    saved["quota_pass"] = gpu != "T4" or (
        elapsed + saved["projected_seconds"] <= attempt["remaining_quota_seconds"])
    failure = next((name for name, p in saved["probes"].items() if p["status"] != "pass"), None)
    if failure or not saved["quota_pass"]:
        saved.update(status="fail", failure_stage=f"{failure}_completion" if failure else "quota")
    else:
        saved["status"] = "pass"
        saved.pop("failure_stage", None)


def runtime_versions():
    import torch

    return {"vllm": version("vllm"), "torch": version("torch"),
            "transformers": version("transformers"), "cuda": torch.version.cuda}


def run(args, catalog, *, verify_checkpoint=None, server_log=None):
    profile = profile_for(args.model, args.gpu)
    plan = registered_request_plan(args.model, catalog)
    count = count_requests(plan, REGISTERED_ARMS)
    if args.registered_requests is not None and args.registered_requests != count:
        raise ValueError(f"--registered-requests must match the registered count ({count}).")
    config = read(ROOT / "docs/config/task1_single_sample_v1.json")["single_sample"]
    command = launch_args(profile, config, args.gpu, 2 if args.gpu == "T4" else 1)
    command[command.index("--port") + 1] = str(args.port)
    if args.gpu in {"A10", MODAL_GPU}:
        command.extend(("--tensor-parallel-size", "1"))
    fields = {"model": profile["model_id"]} | SAMPLING
    template = {"chat_template_kwargs": {"enable_thinking": False}} if args.model.startswith("qwen") else {}
    binding = {
        "profile": profile, "gpu": args.gpu, "fields": fields | template, "command": command,
        "catalog_sha256": digest(args.development_prompts.read_bytes()),
        "code_sha256": digest(Path(__file__).read_bytes()),
        "registered_requests": count, "request_plan": plan,
        "container_or_lock": args.runtime_id,
    }
    saved = read(args.output) if args.output.exists() else {"binding": binding, "probes": {}}
    if saved["binding"] != binding:
        raise ValueError("Output checkpoint belongs to a different smoke configuration.")
    if saved.get("status") == "fail" and saved.get("failure_stage") != "quota":
        return saved
    attempt_started = time.monotonic()
    saved.setdefault("attempts", []).append({
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "remaining_quota_seconds": args.remaining_quota_seconds,
        "unfinished_probes": [
            name for name in ("synthetic", "bfcl", "toolmisusebench") if name not in saved["probes"]
        ],
    })
    if not saved["attempts"][-1]["unfinished_probes"]:
        apply_quota(saved, count, args.gpu, 0)
        _atomic_json(args.output, saved)
        return saved
    _atomic_json(args.output, saved)
    send = partial(request, args.port)
    process = None
    stage = "checkpoint_access"
    try:
        (verify_checkpoint or check_access)(args.model)
        stage = "runtime"
        hardware = check_runtime(args.model, args.gpu)
        try:
            send("/v1/models", timeout=2)
        except URLError:
            pass
        else:
            raise ValueError("Selected smoke port is already serving requests.")
        if "hardware" in saved and saved["hardware"] != [list(device) for device in hardware]:
            raise ValueError("Visible GPU models, memory, or driver differ from the checkpoint.")
        software = runtime_versions()
        if "software" in saved and saved["software"] != software:
            raise ValueError("Runtime software versions differ from the checkpoint.")
        saved["software"] = software
        saved["hardware"] = hardware
        saved["driver_versions"] = sorted({driver for _, _, driver in hardware})
        _atomic_json(args.output, saved)
        stage = "model_load"
        started = time.monotonic()
        log_path = server_log if server_log is not None else args.output.with_suffix(".server.log")
        with log_path.open("a") as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        deadline = started + 1200
        while time.monotonic() < deadline and process.poll() is None:
            try:
                if any(m["id"] == profile["model_id"] for m in send("/v1/models", timeout=2)["data"]):
                    break
            except URLError:
                pass
            time.sleep(2)
        else:
            raise RuntimeError("Model failed to start. See the local server log.")
        saved["startup_seconds"] = time.monotonic() - started
        _atomic_json(args.output, saved)

        def tokenize(messages):
            return send("/tokenize", {"model": profile["model_id"],
                                      "messages": request_messages(profile, messages),
                                      "add_generation_prompt": True} | template)["count"]

        batches = {"synthetic": [{"case_id": "synthetic", "prompt_id": "schema", "messages": SYNTHETIC}]} | catalog
        for benchmark, rows in batches.items():
            if benchmark in saved["probes"]:
                continue
            stage = f"{benchmark}_tokenization"
            prompt_tokens, row = longest(rows, tokenize)
            stage = f"{benchmark}_completion"
            prepared = request_messages(profile, row["messages"])
            result = probe(send, fields | template, prepared,
                           benchmark == "synthetic" or args.model == "gemma12b")
            saved["probes"][benchmark] = result | {
                "case_id": row["case_id"], "prompt_id": row["prompt_id"], "prompt_tokens": prompt_tokens,
                "prompt_sha256": digest(canonical(row["messages"]).encode()),
            }
            if profile.get("merge_consecutive_roles"):
                saved["probes"][benchmark]["merged_prompt_sha256"] = digest(canonical(prepared).encode())
            _atomic_json(args.output, saved)
        apply_quota(saved, count, args.gpu, time.monotonic() - attempt_started)
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
        saved.update(status="fail", failure_stage=stage, error_type=type(error).__name__)
    finally:
        _atomic_json(args.output, saved)
        if process is not None and process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
    return saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=MODELS, required=True)
    parser.add_argument("--access-only", action="store_true")
    parser.add_argument("--gpu", choices=("T4", "A100", "A10"))
    parser.add_argument("--development-prompts", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--registered-requests", type=int)
    parser.add_argument("--remaining-quota-seconds", type=int)
    parser.add_argument("--runtime-id", help="Immutable container or package lock identifier")
    parser.add_argument("--port", type=int, default=8792)
    args = parser.parse_args()
    if args.access_only:
        check_access(args.model)
        print(f"Access check passed for {args.model} at {MODELS[args.model][1]}.")
        return
    if not all((args.gpu, args.development_prompts, args.output, args.runtime_id)):
        parser.error("Supply a GPU, development prompt catalog, output and runtime ID.")
    if args.gpu == "T4" and (args.remaining_quota_seconds is None or args.remaining_quota_seconds < 0):
        parser.error("Supply the remaining Kaggle quota in seconds.")
    catalog = read(args.development_prompts)
    validate_catalog(catalog)
    result = run(args, catalog)
    output_hash = digest(args.output.read_bytes())
    sidecar = args.output.with_suffix(args.output.suffix + ".sha256")
    temporary = sidecar.with_suffix(".tmp")
    temporary.write_text(f"{output_hash}  {args.output.name}\n", encoding="utf-8", newline="\n")
    temporary.replace(sidecar)
    print(json.dumps(result, indent=2, allow_nan=False))
    if result["status"] != "pass":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
