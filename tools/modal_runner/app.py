"""Run Amendment 4 smoke probes on Modal after staging pinned weights on CPU."""

import argparse
import json
import os
import subprocess
from time import monotonic
from pathlib import Path

try:
    import modal
except ModuleNotFoundError as error:
    if error.name != "modal":
        raise
    modal = None

from tools.bfcl_recovery_v1 import amendment2_smoke as registered
from tools.bfcl_recovery_v1.run import write_checksum
from tools.modal_runner.dev_budget import FUNCTION_TIMEOUT
from tools.modal_runner.dev_collection import collect_development
from tools.modal_runner.dev_plan import load_pair
from tools.modal_runner.eval_collection import collect_evaluation
from tools.modal_runner.eval_plan import load_eval_pair, verify_freeze, verify_tag
from tools.modal_runner import n1_collection as n1
from tools.modal_runner import pair_c
from tools.modal_runner import amendment9 as a9
from tools.modal_runner import amendment10 as a10
from tools.modal_runner import amendment11 as a11

IMAGE = (
    "vllm/vllm-openai@sha256:8a69ffad015f138d7170c4ddc429e230a3bc1c1719f67e14324749df200a4b90"
)
GPU = registered.MODAL_GPU
VLLM_VERSION = registered.ENGINE
SAMPLING = registered.SAMPLING
CATALOG_SHA256 = registered.DEVELOPMENT_CATALOG_SHA256
MAX_MODEL_LEN = 8192
VOLUME_ROOT = Path("/vol")
CACHE = VOLUME_ROOT / "hf"
CATALOG = VOLUME_ROOT / "inputs/development-prompts.json"
OUTPUTS = VOLUME_ROOT / "outputs/amendment4"
DEV_OUTPUTS = VOLUME_ROOT / "outputs/amendment6/dev"
EVAL_OUTPUTS = VOLUME_ROOT / "outputs/amendment6/eval"
N1_OUTPUTS = VOLUME_ROOT / "outputs/n1"
C_OUTPUTS = VOLUME_ROOT / "outputs/amendment7/eval/C"
A9_OUTPUTS = VOLUME_ROOT / "outputs/amendment9"
A10_OUTPUTS = VOLUME_ROOT / "outputs/amendment10"
A11_OUTPUTS = VOLUME_ROOT / "outputs/amendment11"
MODELS = tuple(registered.MODELS)


def model_profile(model):
    if model not in MODELS:
        raise ValueError(f"Unknown model {model!r}. Choose from {', '.join(MODELS)}.")
    return registered.profile_for(model, GPU)


def download_weights(model):
    from huggingface_hub import snapshot_download

    profile = model_profile(model)
    # Public checkpoints do not need credentials. Keep gated access failures
    # actionable without logging Hub request details or exception contents.
    token = False if model.startswith("qwen") else os.environ.get("HF_TOKEN")
    if token is None:
        raise RuntimeError("Set HF_TOKEN in the uqroute-hf-token Modal secret.")
    try:
        snapshot_download(
            repo_id=profile["model_id"], revision=profile["model_revision"], token=token,
            cache_dir=CACHE / "hub",
        )
    except Exception as error:
        raise RuntimeError(
            f"Pinned weight download failed for {model} ({type(error).__name__})."
        ) from None
    volume.commit()


def verify_cached_weights(model):
    from huggingface_hub import snapshot_download

    profile = model_profile(model)
    snapshot_download(
        repo_id=profile["model_id"], revision=profile["model_revision"],
        cache_dir=CACHE / "hub", token=False, local_files_only=True,
    )


def archive_failed_smoke(output):
    suffixes = (".json", ".json.sha256", ".log")
    artifacts = tuple(output.with_suffix(suffix) for suffix in suffixes)
    attempt = 1
    while True:
        archived = tuple(output.with_name(f"{output.stem}.attempt{attempt}{suffix}")
                         for suffix in suffixes)
        if not any(path.exists() for path in archived):
            break
        attempt += 1
    for original, destination in zip(artifacts, archived):
        if original.exists():
            original.rename(destination)
    sidecar = archived[1]
    if sidecar.exists():
        # Preserve the recorded digest and make the renamed sidecar verifiable.
        contents = sidecar.read_text(encoding="utf-8")
        sidecar.write_text(contents.replace(output.name, archived[0].name), encoding="utf-8", newline="\n")


def smoke(model):
    profile = model_profile(model)
    # Hugging Face imports happen after this is set, including in the server.
    os.environ["HF_HUB_OFFLINE"] = "1"
    volume.reload()
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    output = OUTPUTS / f"{model}-smoke.json"
    log = output.with_suffix(".log")
    hardware = []
    software = {}
    stage = "gpu_check"
    try:
        if output.exists():
            saved = registered.read(output)
            if saved.get("status") == "pass":
                binding = saved["binding"]
                if (binding["profile"], binding["catalog_sha256"]) != (profile, CATALOG_SHA256):
                    raise ValueError(f"Existing pass belongs to a different smoke configuration: {output}")
                return
            if saved.get("status") == "fail":
                archive_failed_smoke(output)
                volume.commit()
        log.touch(exist_ok=True)
        try:
            hardware = registered.gpu_report("name,memory.total,driver_version")
            registered.check_hardware(model, GPU, hardware)
            stage = "runtime"
            software = registered.runtime_versions()
            config = registered.read(
                registered.ROOT / "docs/config/task1_single_sample_v1.json"
            )["single_sample"]
            if software["vllm"] != VLLM_VERSION or config["server"]["max_model_len"] != MAX_MODEL_LEN:
                raise ValueError("Runtime does not match the registered engine and context length.")
            stage = "catalog_check"
            data = CATALOG.read_bytes()
            if registered.digest(data) != CATALOG_SHA256:
                raise ValueError("Development catalog SHA-256 mismatch.")
            catalog = json.loads(data)
            registered.validate_catalog(catalog)
        except (OSError, ValueError, KeyError, ImportError, subprocess.SubprocessError) as error:
            if output.exists():
                output = output.with_suffix(".preflight-failure.json")
            registered._atomic_json(output, {
                "binding": {"profile": profile, "gpu": GPU, "catalog_sha256": CATALOG_SHA256,
                            "container_or_lock": IMAGE},
                "status": "fail", "failure_stage": stage, "error_type": type(error).__name__,
                "probes": {}, "hardware": hardware, "software": software,
                "driver_versions": sorted({row[2] for row in hardware if len(row) == 3}),
            })
            with log.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(f"Preflight failed at {stage} ({type(error).__name__}).\n")
            write_checksum(output)
            raise RuntimeError(f"{model} failed at {stage}. See {output}.") from None

        args = argparse.Namespace(
            model=model, gpu=GPU, port=8792, output=output, registered_requests=None,
            remaining_quota_seconds=None, development_prompts=CATALOG, runtime_id=IMAGE,
        )
        report = registered.run(args, catalog, verify_checkpoint=verify_cached_weights, server_log=log)
        write_checksum(output)
        if report["status"] != "pass":
            raise RuntimeError(f"{model} failed at {report['failure_stage']}. See {output}.")
    finally:
        volume.commit()


def dev(pair, revision):
    started = monotonic()
    os.environ["HF_HUB_OFFLINE"] = "1"
    volume.reload()
    plan = load_pair(pair)
    return collect_development(
        plan, VOLUME_ROOT / "inputs", DEV_OUTPUTS / pair, image=IMAGE, revision=revision,
        commit=volume.commit, verify_weights=verify_cached_weights, started=started,
    )


def eval(pair, revision, freeze_commit):
    started = monotonic()
    os.environ["HF_HUB_OFFLINE"] = "1"
    volume.reload()
    plan = load_eval_pair(pair)
    return collect_evaluation(
        plan, VOLUME_ROOT / "inputs", EVAL_OUTPUTS / pair, image=IMAGE, revision=revision,
        commit=volume.commit, verify_weights=verify_cached_weights, started=started,
        freeze_commit=freeze_commit,
    )


def n1_run(stage, revision, tag_commit):
    started = monotonic()
    os.environ["HF_HUB_OFFLINE"] = "1"
    volume.reload()
    plan = n1.n1_plan()
    cutoff = cutoff_sha = None
    if stage == "evaluation":
        cutoff, cutoff_sha = n1.frozen_n1_cutoff()
    folder = "dev" if stage == "development" else "eval"
    return n1.collect_n1(
        stage, plan, VOLUME_ROOT / "inputs", N1_OUTPUTS / folder,
        source=(DEV_OUTPUTS if stage == "development" else EVAL_OUTPUTS) / "A",
        image=IMAGE, revision=revision, commit=volume.commit, verify_weights=verify_cached_weights,
        started=started, cutoff=cutoff, cutoff_sha256=cutoff_sha, tag_commit=tag_commit,
    )


def c_eval(revision, tag_commit):
    started = monotonic()
    os.environ["HF_HUB_OFFLINE"] = "1"
    volume.reload()
    plan = pair_c.load_c_plan()
    source = EVAL_OUTPUTS / "A"
    pair_c.check_seed_source(source)
    return collect_evaluation(
        plan, VOLUME_ROOT / "inputs", C_OUTPUTS, image=IMAGE, revision=revision,
        commit=volume.commit, verify_weights=verify_cached_weights, started=started,
        freeze_commit=tag_commit, seed_source=source,
    )


def a9_run(stage, revision, tag_commit):
    started = monotonic()
    os.environ["HF_HUB_OFFLINE"] = "1"
    volume.reload()
    plan = a9.a9_plan()
    folder = a9.STAGES[stage][1]
    source = (DEV_OUTPUTS if stage == "development" else EVAL_OUTPUTS) / "A"
    a9.check_seed_source(source, a9.AMENDMENT6 / folder / "A" / "manifest.json")
    return a9.collect(
        stage, plan, VOLUME_ROOT / "inputs", A9_OUTPUTS / folder, source=source, image=IMAGE,
        revision=revision, commit=volume.commit, verify_weights=verify_cached_weights,
        started=started, tag_commit=tag_commit,
    )


def a10_run(stage, revision, tag_commit):
    started = monotonic()
    os.environ["HF_HUB_OFFLINE"] = "1"
    volume.reload()
    plan = a10.a10_plan()
    folder = a10.STAGES[stage][1]
    source = (DEV_OUTPUTS if stage == "development" else EVAL_OUTPUTS) / "A"
    a10.check_seed_source(source, a10.AMENDMENT6 / folder / "A" / "manifest.json")
    return a10.collect(
        stage, plan, VOLUME_ROOT / "inputs", A10_OUTPUTS / folder, source=source, image=IMAGE,
        revision=revision, commit=volume.commit, verify_weights=verify_cached_weights,
        started=started, tag_commit=tag_commit,
    )


def a11_run(stage, revision, tag_commit):
    started = monotonic()
    os.environ["HF_HUB_OFFLINE"] = "1"
    volume.reload()
    plan = a11.a11_plan()
    folder = a11.STAGES[stage][1]
    source = (DEV_OUTPUTS if stage == "development" else EVAL_OUTPUTS) / "A"
    a11.check_seed_source(source, a11.AMENDMENT6 / folder / "A" / "manifest.json")
    return a11.collect(
        stage, plan, VOLUME_ROOT / "inputs", A11_OUTPUTS / folder, source=source, image=IMAGE,
        revision=revision, commit=volume.commit, verify_weights=verify_cached_weights,
        started=started, tag_commit=tag_commit,
    )


def check_committed(paths, root=registered.ROOT):
    """Smoke and allocation evidence must be committed and unchanged before a GPU is allocated."""
    for path in paths:
        tracked = subprocess.run(["git", "-C", str(root), "ls-files", "--error-unmatch", path],
                                 capture_output=True, text=True)
        if tracked.returncode != 0:
            raise ValueError(f"Commit {path} before running.")
    status = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--", *paths],
                            capture_output=True, text=True, check=True).stdout.strip()
    if status:
        raise ValueError(f"Uncommitted changes: {status.splitlines()[0]}")


def main(model: str = "", step: str = "smoke", pair: str = ""):
    if step == "dev":
        if model:
            raise ValueError("Use --pair instead of --model for development.")
        plan = load_pair(pair)
        revision = subprocess.check_output(
            ["git", "-C", str(registered.ROOT), "rev-parse", "HEAD"], text=True,
        ).strip()
        for name in plan["models"].values():
            download_weights.remote(name)
        result = dev.remote(pair, revision)
        print(json.dumps(result, indent=2))
    elif step == "eval":
        if model:
            raise ValueError("Use --pair instead of --model for evaluation.")
        freeze_commit = verify_freeze(pair)
        plan = load_eval_pair(pair)
        revision = subprocess.check_output(
            ["git", "-C", str(registered.ROOT), "rev-parse", "HEAD"], text=True,
        ).strip()
        for name in plan["models"].values():
            download_weights.remote(name)
        result = eval.remote(pair, revision, freeze_commit)
        print(json.dumps(result, indent=2))
    elif step in {"n1-dev", "n1-eval"}:
        stage = "development" if step == "n1-dev" else "evaluation"
        plan = n1.n1_plan()
        if stage == "development":
            tag_commit = verify_tag(n1.PREREG_TAG, ["docs/research_track_v1/N1_ERROR_MESSAGE_ABLATION_PREREG.md",
                                                    "config/n1_error_message_ablation_v1.json"],
                                    what="merge and tag the N1 preregistration first")
            n1.check_allocation(plan)
        else:
            tag_commit = verify_tag(n1.FREEZE_TAG, ["docs/evidence/n1/cutoff"],
                                    what="commit and tag the N1 stripped cutoff before evaluation")
            n1.frozen_n1_cutoff()
        revision = subprocess.check_output(
            ["git", "-C", str(registered.ROOT), "rev-parse", "HEAD"], text=True,
        ).strip()
        for name in plan["models"].values():
            download_weights.remote(name)
        print(json.dumps(n1_run.remote(stage, revision, tag_commit), indent=2))
    elif step == "c-eval":
        tag_commit = verify_tag(pair_c.PREREG_TAG, pair_c.FROZEN_PATHS,
                                what="merge and tag the Amendment 7 registration first")
        check_committed([p.relative_to(registered.ROOT).as_posix() for p in (
            pair_c.SMOKE, pair_c.SMOKE.with_suffix(".json.sha256"),
            pair_c.ALLOCATION, pair_c.ALLOCATION.with_suffix(".json.sha256"))])
        plan = pair_c.load_c_plan()
        pair_c.check_allocation(plan)
        revision = subprocess.check_output(
            ["git", "-C", str(registered.ROOT), "rev-parse", "HEAD"], text=True,
        ).strip()
        for name in plan["models"].values():
            download_weights.remote(name)
        print(json.dumps(c_eval.remote(revision, tag_commit), indent=2))
    elif step in {"a9-dev", "a9-eval"}:
        stage = "development" if step == "a9-dev" else "evaluation"
        tag_commit = verify_tag(a9.PREREG_TAG, a9.FROZEN_PATHS,
                                what="merge and tag the Amendment 9 registration first")
        evidence = [a9.ALLOCATION, a9.ALLOCATION.with_suffix(".json.sha256")]
        if stage == "evaluation":
            evidence += [a9.DEV_SUMMARY, a9.DEV_SUMMARY.with_suffix(".json.sha256")]
        check_committed([p.relative_to(registered.ROOT).as_posix() for p in evidence])
        plan = a9.a9_plan()
        a9.check_allocation(plan)
        if stage == "evaluation":
            a9.check_dev_complete()
        revision = subprocess.check_output(
            ["git", "-C", str(registered.ROOT), "rev-parse", "HEAD"], text=True,
        ).strip()
        for name in plan["models"].values():
            download_weights.remote(name)
        print(json.dumps(a9_run.remote(stage, revision, tag_commit), indent=2))
    elif step in {"a10-dev", "a10-eval"}:
        stage = "development" if step == "a10-dev" else "evaluation"
        tag_commit = verify_tag(a10.PREREG_TAG, a10.FROZEN_PATHS,
                                what="merge and tag the Amendment 10 registration first")
        evidence = [a10.ALLOCATION, a10.ALLOCATION.with_suffix(".json.sha256")]
        if stage == "evaluation":
            evidence += [a10.DEV_SUMMARY, a10.DEV_SUMMARY.with_suffix(".json.sha256")]
        check_committed([p.relative_to(registered.ROOT).as_posix() for p in evidence])
        plan = a10.a10_plan()
        a10.check_allocation(plan)
        if stage == "evaluation":
            a10.check_dev_complete()
        revision = subprocess.check_output(
            ["git", "-C", str(registered.ROOT), "rev-parse", "HEAD"], text=True,
        ).strip()
        for name in plan["models"].values():
            download_weights.remote(name)
        print(json.dumps(a10_run.remote(stage, revision, tag_commit), indent=2))
    elif step in {"a11-dev", "a11-eval"}:
        stage = "development" if step == "a11-dev" else "evaluation"
        tag_commit = verify_tag(a11.PREREG_TAG, a11.FROZEN_PATHS,
                                what="merge and tag the Amendment 11 registration first")
        evidence = [a11.ALLOCATION, a11.ALLOCATION.with_suffix(".json.sha256")]
        if stage == "evaluation":
            evidence += [a11.DEV_SUMMARY, a11.DEV_SUMMARY.with_suffix(".json.sha256")]
        check_committed([p.relative_to(registered.ROOT).as_posix() for p in evidence])
        plan = a11.a11_plan()
        a11.check_allocation(plan)
        if stage == "evaluation":
            a11.check_dev_complete()
        revision = subprocess.check_output(
            ["git", "-C", str(registered.ROOT), "rev-parse", "HEAD"], text=True,
        ).strip()
        download_weights.remote(plan["models"][a11.ROLE])
        print(json.dumps(a11_run.remote(stage, revision, tag_commit), indent=2))
    elif step == "smoke":
        model_profile(model)
        download_weights.remote(model)
        smoke.remote(model)
    else:
        raise ValueError(
            "Choose one of: smoke, dev, eval, n1-dev, n1-eval, c-eval, a9-dev, a9-eval, a10-dev, "
            "a10-eval."
        )


if modal is not None:
    app = modal.App("uqroute-tc")
    volume = modal.Volume.from_name("uqroute", create_if_missing=True)
    secret = modal.Secret.from_name("uqroute-hf-token")
    repo = registered.ROOT
    remote = "/root/uqroute-tc"
    preflight = repo / "docs/evidence/amendment6_preflight_manifest.json"
    smoke_reports = repo / "docs/evidence/amendment4/smoke"
    image = (
        modal.Image.from_registry(IMAGE)
        .entrypoint([])
        # Modal discovers Python as "python". Keep the pinned image's
        # interpreter and its installed vLLM stack.
        .run_commands(
            "printf '%s\\n' '#!/bin/sh' 'exec python3 \"$@\"' > /usr/local/bin/python",
            "printf '%s\\n' '#!/bin/sh' 'exec python3 -m pip \"$@\"' > /usr/local/bin/pip",
            "chmod +x /usr/local/bin/python /usr/local/bin/pip",
            "python --version && pip --version",
            'python -c "from importlib.metadata import version; '
            f"assert version('vllm') == '{VLLM_VERSION}'\"",
        )
        .apt_install("git")
        .run_commands("git --version")
        .env({"HF_HOME": CACHE.as_posix(), "PYTHONPATH": f"{remote}:{remote}/src:/root"})
        .add_local_dir(repo / "src", f"{remote}/src")
        .add_local_dir(repo / "tools", f"{remote}/tools")
        .add_local_file(repo / "config/bfcl_multiturn_panel_v1.json",
                        f"{remote}/config/bfcl_multiturn_panel_v1.json")
        .add_local_file(repo / "docs/config/task1_single_sample_v1.json",
                        f"{remote}/docs/config/task1_single_sample_v1.json")
        .add_local_file(repo / "notebooks/UQRoute_TC_Main_Experiments_Kaggle.ipynb",
                        f"{remote}/notebooks/UQRoute_TC_Main_Experiments_Kaggle.ipynb")
        .add_local_file(preflight, f"{remote}/docs/evidence/{preflight.name}")
        .add_local_file(preflight.with_suffix(".json.sha256"),
                        f"{remote}/docs/evidence/{preflight.name}.sha256")
        .add_local_dir(smoke_reports, f"{remote}/docs/evidence/amendment4/smoke",
                       ignore=["*.log", "*.attempt*"])
        .add_local_dir(repo / "docs/evidence/amendment6", f"{remote}/docs/evidence/amendment6",
                       ignore=["*.log", "*.zip", "*.zip.sha256", "eval/**"])
        .add_local_file(repo / "config/n1_error_message_ablation_v1.json",
                        f"{remote}/config/n1_error_message_ablation_v1.json")
        .add_local_dir(repo / "docs/evidence/n1", f"{remote}/docs/evidence/n1")
        .add_local_file(repo / "config/amendment7_stronger_fallback_v1.json",
                        f"{remote}/config/amendment7_stronger_fallback_v1.json")
        .add_local_dir(repo / "docs/evidence/amendment7", f"{remote}/docs/evidence/amendment7",
                       ignore=["*.log", "*.zip", "*.zip.sha256", "eval/**"])
        .add_local_file(repo / "config/amendment9_changed_call_v1.json",
                        f"{remote}/config/amendment9_changed_call_v1.json")
        .add_local_file(repo / "config/amendment10_unstated_change_v1.json",
                        f"{remote}/config/amendment10_unstated_change_v1.json")
        .add_local_file(repo / "config/amendment11_replan_fallback_v1.json",
                        f"{remote}/config/amendment11_replan_fallback_v1.json")
        .add_local_file(repo / "docs/evidence/amendment6/eval/A/manifest.json",
                        f"{remote}/docs/evidence/amendment6/eval/A/manifest.json")
        .add_local_file(repo / "docs/evidence/amendment6/eval/A/manifest.json.sha256",
                        f"{remote}/docs/evidence/amendment6/eval/A/manifest.json.sha256")
    )
    download_weights = app.function(
        image=image, volumes={VOLUME_ROOT.as_posix(): volume}, secrets=[secret],
        timeout=3600, max_containers=1,
    )(download_weights)
    smoke = app.function(
        image=image, volumes={VOLUME_ROOT.as_posix(): volume}, gpu=GPU, cpu=8, memory=65536,
        timeout=3600, max_containers=1,
    )(smoke)
    dev = app.function(
        image=image, volumes={VOLUME_ROOT.as_posix(): volume}, gpu=GPU, cpu=8, memory=65536,
        timeout=FUNCTION_TIMEOUT, max_containers=1,
    )(dev)
    eval = app.function(
        image=image, volumes={VOLUME_ROOT.as_posix(): volume}, gpu=GPU, cpu=8, memory=65536,
        timeout=FUNCTION_TIMEOUT, max_containers=1,
    )(eval)
    n1_run = app.function(
        image=image, volumes={VOLUME_ROOT.as_posix(): volume}, gpu=GPU, cpu=8, memory=65536,
        timeout=FUNCTION_TIMEOUT, max_containers=1,
    )(n1_run)
    a9_run = app.function(
        image=image, volumes={VOLUME_ROOT.as_posix(): volume}, gpu=GPU, cpu=8, memory=65536,
        timeout=FUNCTION_TIMEOUT, max_containers=1,
    )(a9_run)
    a10_run = app.function(
        image=image, volumes={VOLUME_ROOT.as_posix(): volume}, gpu=GPU, cpu=8, memory=65536,
        timeout=FUNCTION_TIMEOUT, max_containers=1,
    )(a10_run)
    a11_run = app.function(
        image=image, volumes={VOLUME_ROOT.as_posix(): volume}, gpu=GPU, cpu=8, memory=65536,
        timeout=FUNCTION_TIMEOUT, max_containers=1,
    )(a11_run)
    c_eval = app.function(
        image=image, volumes={VOLUME_ROOT.as_posix(): volume}, gpu=GPU, cpu=8, memory=65536,
        timeout=FUNCTION_TIMEOUT, max_containers=1,
    )(c_eval)
    main = app.local_entrypoint()(main)
