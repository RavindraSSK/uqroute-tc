"""Build the self-contained Colab launcher from verified reference-free static plans."""

from __future__ import annotations

import argparse
import base64
import io
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from tools.development_audits.full_development_scoring_v1 import score_full as evidence
from tools.held_out_evaluation_v1.execution import load_plan, read_json
from tools.held_out_evaluation_v1.plan import REPO
from tools.held_out_evaluation_v1.serve import MAX_BUDGET_SECONDS, MAX_REQUEST_LIMIT

SOURCE_FILES = (
    "docs/config/held_out_protocol_v1.json",
    "docs/config/task1_single_sample_v1.json",
    "src/uqroute_tc/__init__.py",
    "src/uqroute_tc/data/__init__.py",
    "src/uqroute_tc/data/identity.py",
    "src/uqroute_tc/routing/__init__.py",
    "tools/development_audits/full_development_scoring_v1/score_full.py",
    "tools/development_audits/full_development_v1/common.py",
    "tools/development_audits/recovery_development_v1/prepare.py",
    "tools/development_audits/recovery_fallback_smoke_v1/ledger.py",
    "tools/held_out_evaluation_v1/partition.py",
    "tools/held_out_evaluation_v1/plan.py",
    "tools/held_out_evaluation_v1/execution.py",
    "tools/held_out_evaluation_v1/serve.py",
)

INTRO = """# UQRoute-TC held-out static evaluation

Open this notebook in [Google Colab](https://colab.research.google.com/) with a hosted GPU.
It contains the four verified static request plans. It saves evidence on Drive in one folder
per model and skips occupied slots when resuming.

| Model key | Colab GPU | Planned static requests |
|---|---|---:|
| `qwen14b_awq` | T4 | 713 |
| `qwen15b` | L4 | 713 |
| `llama3b` | L4 | 713 |
| `qwen7b` | L4 | 713 |

1. Select the GPU for the chosen model and set the maximum number of new requests and
   the inference time budget. Enter the balance if Colab shows it.
2. Run **Export evidence** after the collection cell finishes. Keep the resulting ZIP and use
   the same Drive folder for later sessions.
3. For Llama 3B, add your authorized Hugging Face token to Colab Secrets as `HF_TOKEN`.

CPU preparation found 654 runnable perturbed rows and 59 clean anchors per model.
The runtime verifies tokenization and log probabilities before submitting held-out requests.
It shuts down the model server when the cell ends. Disconnect Colab after exporting.
Longer batches reuse one model startup and tokenizer check. The time budget stops dispatch
between requests. Setup and the final in-flight request can add time.
"""
CONFIG = """MODEL_KEY = "qwen14b_awq" # @param ["qwen14b_awq", "qwen15b", "llama3b", "qwen7b"]
REQUEST_LIMIT = 100 # @param {type:"integer"}
BUDGET_SECONDS = 1200 # @param {type:"integer"}
CURRENT_QUOTA = "not displayed" # @param {type:"string"}
COLLECT = True # @param {type:"boolean"}
"""
COLLECT = """# @title Verify runtime and collect a bounded batch
import base64
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

from google.colab import drive

TARGET_GPU = "T4" if MODEL_KEY == "qwen14b_awq" else "L4"
assert MODEL_KEY in MANIFESTS, "Select a model from the configuration cell."
assert 1 <= REQUEST_LIMIT <= MAX_REQUEST_LIMIT and 1 <= BUDGET_SECONDS <= MAX_BUDGET_SECONDS
assert CURRENT_QUOTA.strip(), "Enter the displayed balance or 'not displayed'."
gpu = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                     capture_output=True, text=True, check=True)
assert re.search(r"\\b" + TARGET_GPU + r"\\b", gpu.stdout), f"Select a Colab {TARGET_GPU} GPU."
drive.mount("/content/drive")
ROOT = Path("/content/drive/MyDrive/UQRoute-TC/held_out_v1")
LEDGER = ROOT / "static" / MODEL_KEY
ROOT.mkdir(parents=True, exist_ok=True)
if (LEDGER / ".writer.lock").exists():
    raise RuntimeError("A prior writer lock is present. Preserve the Drive folder for review.")

payload = base64.b64decode(BUNDLE)
assert hashlib.sha256(payload).hexdigest() == BUNDLE_SHA
project = Path("/content/uqroute_held_out_v1_" + BUNDLE_SHA[:12])
project.mkdir(exist_ok=True)
with ZipFile(io.BytesIO(payload)) as archive:
    for item in archive.infolist():
        path = Path(item.filename)
        assert not path.is_absolute() and ".." not in path.parts and not item.is_dir()
        target = project / path
        target.parent.mkdir(parents=True, exist_ok=True)
        source = archive.read(item)
        if target.exists():
            assert target.read_bytes() == source, "A local package file differs."
        else:
            with target.open("xb") as output:
                output.write(source)

venv = Path("/content/uqroute_held_out_v1_venv")
python = venv / "bin/python"
if not python.is_file():
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True)
ready = venv / ".approved_dependencies_ready"
if not ready.is_file():
    if subprocess.run([sys.executable, "-m", "pip", "--version"],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
        installer = [sys.executable, "-m", "pip", "--python", str(python), "install"]
    elif uv := shutil.which("uv"):
        installer = [uv, "pip", "install", "--python", str(python)]
    else:
        raise RuntimeError("Host pip or uv is required to install the serving environment.")
    print("Installing pinned serving dependencies.", flush=True)
    subprocess.run([*installer, "pip", "vllm==0.30.0", "transformers==5.20.2",
                    "torch==2.13.0", "ninja"], check=True)
    subprocess.run([str(python), "-m", "pip", "check"], check=True)
    ready.touch()

env = os.environ.copy()
env["PYTHONPATH"] = str(project / "src")
env["PATH"] = str(python.parent) + os.pathsep + env["PATH"]
env["VIRTUAL_ENV"] = str(venv)
if MODEL_KEY == "llama3b" and not env.get("HF_TOKEN"):
    from google.colab import userdata

    env["HF_TOKEN"] = userdata.get("HF_TOKEN")
args = [str(python), "-m", "tools.held_out_evaluation_v1.serve",
        "--plan", str(project / "static" / MODEL_KEY), "--manifest-sha256", MANIFESTS[MODEL_KEY],
        "--output", str(LEDGER), "--quota", CURRENT_QUOTA,
        "--request-limit", str(REQUEST_LIMIT), "--budget-seconds", str(BUDGET_SECONDS)]
if COLLECT:
    args.append("--collect")
subprocess.run(args, cwd=project, env=env, check=True)
"""
EXPORT = """# @title Export evidence for the selected model
import hashlib
import json
import uuid
from zipfile import ZIP_DEFLATED, ZipFile
from google.colab import files

path = ROOT / ("uqroute_heldout_static_" + MODEL_KEY + "_" + uuid.uuid4().hex[:8] + ".zip")
folders = [LEDGER, LEDGER.parent / "runtime_sessions" / MODEL_KEY]
assert any(folder.is_dir() for folder in folders), "Run the runtime check first."
assert not (LEDGER / ".writer.lock").exists(), "Wait for collection to finish before exporting."
with ZipFile(path, "x", ZIP_DEFLATED) as archive:
    index = {}
    for folder in folders:
        for item in sorted(folder.rglob("*")):
            assert not item.is_symlink(), "Unexpected symlink in experiment evidence."
            if item.is_file():
                name = item.relative_to(ROOT).as_posix()
                raw = item.read_bytes()
                index[name] = hashlib.sha256(raw).hexdigest()
                archive.writestr(name, raw)
    archive.writestr("export_file_hashes.json", json.dumps(index, sort_keys=True) + "\\n")
with ZipFile(path) as archive:
    assert archive.testzip() is None
    assert all(hashlib.sha256(archive.read(name)).hexdigest() == fingerprint
               for name, fingerprint in index.items())
print(f"Saved {path.name} on Drive with {len(index)} verified files.")
files.download(str(path))
"""


def build(plans, output):
    return write_notebook(plans, output, SOURCE_FILES, INTRO, CONFIG, COLLECT, EXPORT)


def write_notebook(plans, output, source_files, intro, config, collect, export, *, model_keys=None):
    summary = read_json(plans / "preparation_summary.json")
    manifests = summary["static_plan_sha256"]
    expected_models = {"qwen14b_awq", "qwen15b", "llama3b", "qwen7b"}
    if set(manifests) != expected_models or summary["static_requests_per_model"] != 713:
        raise ValueError("Unexpected product evaluation coverage")
    if model_keys is not None:
        manifests = {key: manifests[key] for key in model_keys}
    bindings = {key: (plans / "static" / key, sha, 713) for key, sha in manifests.items()}
    return write_bound_notebook(output, source_files, intro, config, collect, export,
                                stage="static", bindings=bindings)


def write_bound_notebook(output, source_files, intro, config, collect, export, *, stage, bindings):
    bundle = io.BytesIO()
    manifests = {}
    with ZipFile(bundle, "w", ZIP_DEFLATED) as archive:
        for name in source_files:
            archive.writestr(name, evidence.regular(REPO / name))
        for model, (folder, fingerprint, request_count) in bindings.items():
            manifest, requests, *_ = load_plan(folder, fingerprint)
            if (
                manifest["model_key"] != model
                or manifest["stage"] != stage
                or len(requests) != request_count
            ):
                raise ValueError("Model request plan differs from preparation summary")
            manifests[model] = fingerprint
            for name in ("manifest.json", "requests.json"):
                archive.writestr(f"{stage}/{model}/{name}", evidence.regular(folder / name))
    raw = bundle.getvalue()
    data = base64.b64encode(raw).decode()
    values = (
        f"BUNDLE_SHA = {evidence.sha(raw)!r}\nMANIFESTS = {manifests!r}\nBUNDLE = {data!r}\n"
        f"MAX_REQUEST_LIMIT = {MAX_REQUEST_LIMIT}\nMAX_BUDGET_SECONDS = {MAX_BUDGET_SECONDS}\n"
    )
    cells = []
    for kind, name, source in (
        ("markdown", "overview", intro),
        ("code", "config", config),
        ("code", "collect", values + collect),
        ("code", "export", export),
    ):
        cell = {
            "cell_type": kind,
            "id": name,
            "metadata": {},
            "source": source.splitlines(keepends=True),
        }
        if kind == "code":
            compile(source, name, "exec")
            cell |= {"execution_count": None, "outputs": []}
        cells.append(cell)
    notebook = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "colab": {"provenance": []},
            "kernelspec": {"display_name": "Python 3", "name": "python3"},
            "accelerator": "GPU",
        },
        "cells": cells,
    }
    with output.open("x", encoding="utf-8") as file:
        json.dump(notebook, file, ensure_ascii=False, indent=1)
        file.write("\n")
    return len(raw)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--plans", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    print(f"Verified reference-free bundle bytes: {build(args.plans, args.output)}")


if __name__ == "__main__":
    main()
