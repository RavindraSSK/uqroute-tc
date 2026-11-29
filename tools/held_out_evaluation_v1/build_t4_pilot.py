"""Build the Kaggle notebook from pinned development requests without labels or outputs."""

from __future__ import annotations

import argparse
import base64
import io
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from tools.development_audits.full_development_scoring_v1 import score_full as evidence
from tools.development_audits.static_operating_points_v1.fit import MODELS
from tools.held_out_evaluation_v1.build_notebook import COLLECT, EXPORT, SOURCE_FILES
from tools.held_out_evaluation_v1.execution import digest
from tools.held_out_evaluation_v1.plan import REPO, load_frozen
from tools.held_out_evaluation_v1.t4_development_pilot import MODEL_KEYS, PILOT_SIZE, SCOPE

INTRO = """# UQRoute-TC development pilot on Kaggle T4

Select **GPU T4 ×2**, enable Internet, and keep the notebook private. Run five requests
with `MODEL_KEY = "qwen15b"` first, then export the pilot ZIP. The notebook contains 30
matched development requests per model. In the same session, rerunning a model skips
occupied request slots. Export each model before its session ends.

Qwen 1.5B and Llama 3B use one T4. Qwen 7B uses both T4s. Run one model at a time.
Llama 3B needs your authorized `HF_TOKEN` in Kaggle Secrets. Qwen uses its public weights.
The model revisions and generation settings match the saved development runs. The
candidate runtime uses FP16, the T4 attention profile, and tensor parallelism for Qwen 7B.
"""
CONFIG = """MODEL_KEY = "qwen15b"  # qwen15b, llama3b, qwen7b
REQUEST_LIMIT = 5
BUDGET_SECONDS = 1200
"""
WORKING = """assert MODEL_KEY in MANIFESTS, "Select a small model from the configuration cell."
assert 1 <= REQUEST_LIMIT <= 30 and 1 <= BUDGET_SECONDS <= 3600
TP = 2 if MODEL_KEY == "qwen7b" else 1
gpu = subprocess.run(["nvidia-smi", "--query-gpu=uuid,name", "--format=csv,noheader"],
                     capture_output=True, text=True, check=True)
devices = [line.split(",", 1)[0].strip() for line in gpu.stdout.splitlines()
           if re.search(r"\\bT4\\b", line)]
if len(devices) < TP:
    raise RuntimeError(f"Select Kaggle GPU T4 ×2 for this {TP}-GPU pilot profile.")
ROOT = Path("/kaggle/working/uqroute_t4_development_pilot") / MODEL_KEY
LEDGER = ROOT / "pilot" / MODEL_KEY
if (LEDGER / ".writer.lock").exists():
    raise RuntimeError("A prior writer lock is present. Preserve the working folder for review.")
"""


def select_cases(rows):
    """Take one clean case and five distinct perturbation types per benchmark."""
    selected = []
    for benchmark in sorted({row["benchmark"] for row in rows}):
        ordered = sorted(
            (r for r in rows if r["benchmark"] == benchmark),
            key=lambda r: digest(["t4-development-pilot-v1", r["case_key"]]),
        )
        clean = next(r for r in ordered if r["source_file"] == "clean.jsonl")
        selected.append(clean)
        sources, groups = {"clean.jsonl"}, {clean["canonical_base_id"]}
        for row in ordered:
            source, group = row["source_file"], row["canonical_base_id"]
            if source in sources or group in groups:
                continue
            selected.append(row)
            sources.add(source)
            groups.add(group)
            if len(sources) == 6:
                break
    if len(selected) != PILOT_SIZE:
        raise ValueError("Expected six development cases from each of five benchmarks")
    return [row["case_key"] for row in selected]


def build(archives, output):
    _, approved, _, models, *_ = load_frozen()
    inputs = {}
    archive_hashes = {}
    for key in MODEL_KEYS:
        source_rules = MODELS[key][0].policy()
        raw = evidence.checked(archives[key], source_rules["archive_sha256"], {})
        archive_hashes[key] = evidence.sha(raw)
        with ZipFile(io.BytesIO(raw)) as prior:
            source_manifest = prior.read("prepared/manifest.json")
            manifest = evidence.loads(source_manifest)
            rows = evidence.loads(prior.read("prepared/requests.json"))
        if (
            evidence.sha(source_manifest) != source_rules["prepared_manifest_sha256"]
            or manifest["scope"] != "corrected-primary-development-only"
            or manifest["held_out_access_enabled"] is not False
            or manifest["model_settings"] != models[key]
            or digest(rows) != manifest["requests_sha256"]
        ):
            raise ValueError("Expected the pinned BF16 development request plan")
        inputs[key] = evidence.unique_index(rows)
    chosen = select_cases(inputs["qwen15b"].values())
    bundles = io.BytesIO()
    manifests = {}
    with ZipFile(bundles, "w", ZIP_DEFLATED) as bundle:
        for name in (*SOURCE_FILES, "tools/held_out_evaluation_v1/t4_development_pilot.py"):
            bundle.writestr(name, evidence.regular(REPO / name))
        for key, index in inputs.items():
            rows = [index[case] for case in chosen]
            for r in rows:
                original = inputs["qwen15b"][r["case_key"]]
                if any(
                    r[f] != original[f] for f in ("benchmark", "source_file", "messages_sha256")
                ):
                    raise ValueError("Small-model development prompts differ")
            manifest = {
                "scope": SCOPE,
                "model_key": key,
                "requests_sha256": digest(rows),
                "reference_archive_sha256": archive_hashes[key],
                "approved_held_out_protocol_sha256": approved,
            }
            data = (evidence.canonical(manifest) + "\n").encode()
            manifests[key] = evidence.sha(data)
            bundle.writestr(f"pilot/{key}/manifest.json", data)
            bundle.writestr(f"pilot/{key}/requests.json", evidence.canonical(rows) + "\n")
    raw = bundles.getvalue()
    values = (
        f"BUNDLE_SHA = {evidence.sha(raw)!r}\nMANIFESTS = {manifests!r}\n"
        f"BUNDLE = {base64.b64encode(raw).decode()!r}\n"
    )
    unpack_start = COLLECT.index("payload = base64.b64decode")
    install_start = COLLECT.index("venv = Path(")
    headers = COLLECT.split("from google.colab import drive", 1)[0]
    unpack = COLLECT[unpack_start:install_start].replace(
        "/content/uqroute_held_out", "/tmp/uqroute_t4_pilot"
    )
    install = COLLECT[install_start : COLLECT.index("env = os.environ.copy()")].replace(
        "/content/", "/tmp/"
    )
    run = """env = os.environ | {"CUDA_VISIBLE_DEVICES": ",".join(devices[:TP]),
                    "PYTHONPATH": str(project / "src"), "VIRTUAL_ENV": str(venv),
                    "PATH": str(python.parent) + os.pathsep + os.environ["PATH"]}
if MODEL_KEY == "llama3b" and not env.get("HF_TOKEN"):
    from kaggle_secrets import UserSecretsClient

    env["HF_TOKEN"] = UserSecretsClient().get_secret("HF_TOKEN")
subprocess.run([str(python), "-m", "tools.held_out_evaluation_v1.t4_development_pilot",
                "--plan", str(project / "pilot" / MODEL_KEY),
                "--manifest-sha256", MANIFESTS[MODEL_KEY], "--output", str(LEDGER),
                "--request-limit", str(REQUEST_LIMIT), "--budget-seconds", str(BUDGET_SECONDS)],
               cwd=project, env=env, check=True)
"""
    export = EXPORT.replace(
        "from google.colab import files", "from IPython.display import FileLink, display"
    )
    export = export.replace("uqroute_heldout_static_", "uqroute_t4_dev_pilot_")
    export = export.replace(" on Drive with ", " with ")
    export = export.replace(
        "files.download(str(path))", 'display(FileLink(str(path.relative_to("/kaggle/working"))))'
    )
    cells = []
    for kind, name, source in (
        ("markdown", "overview", INTRO),
        ("code", "config", CONFIG),
        ("code", "collect", values + headers + WORKING + unpack + install + run),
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
    with output.open("x", encoding="utf-8") as file:
        json.dump(
            {
                "nbformat": 4,
                "nbformat_minor": 5,
                "metadata": {"kernelspec": {"display_name": "Python 3", "name": "python3"}},
                "cells": cells,
            },
            file,
            indent=1,
        )
        file.write("\n")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for key in MODEL_KEYS:
        cli.add_argument(f"--{key}", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    build({key: getattr(args, key) for key in MODEL_KEYS}, args.output)


if __name__ == "__main__":
    main()
