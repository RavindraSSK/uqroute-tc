"""Build a Kaggle front end for the pinned static evaluation runner."""

from __future__ import annotations

import argparse
from pathlib import Path

from tools.held_out_evaluation_v1.build_notebook import (
    COLLECT,
    CONFIG,
    EXPORT,
    SOURCE_FILES,
    write_bound_notebook,
    write_notebook,
)
from tools.held_out_evaluation_v1.execution import (
    KAGGLE_T4_AMENDMENT,
    KAGGLE_T4_RECOVERY_AMENDMENT,
    read_json,
)
from tools.held_out_evaluation_v1.plan import REPO

INTRO = """# UQRoute-TC held-out static evaluation on Kaggle

1. Import this notebook into Kaggle and keep it private. Select **GPU T4 ×2** for `qwen14b_awq`
   and turn on Internet. The serving process uses one T4 to match the frozen profile.
2. To start from zero, set `START_FRESH = True` and leave `CHECKPOINT_FILENAME` blank.
   To resume an exported run, set `START_FRESH = False`, attach its latest ZIP as a private
   input, and set `CHECKPOINT_FILENAME` to the exact filename. Keep each model on one
   platform at a time. Keep Colab exports if you start a new ledger.
3. Run with `COLLECT = False` first. The GPU preflight checks the frozen model and tokenization,
   then runs a synthetic probe. Once it passes, set `COLLECT = True` and run the cells again.
4. Run **Export evidence** and download the ZIP from the output files before ending an
   interactive session. To resume in a new session, use the checkpoint import in step 2.

The other three static models require an L4. Use them on Kaggle only if your account offers
that accelerator. Llama 3B also requires your authorized `HF_TOKEN` in Kaggle Secrets.
The imported inputs are read-only. Evidence is written under `/kaggle/working`.
"""

T4_INTRO = """# UQRoute-TC held-out static evaluation on Kaggle T4

Keep this notebook private. Select **GPU T4 ×2** and turn on Internet.
All three models run in FP16 under the approved runtime amendment. The request
plans and development-fit routing thresholds are the approved originals.

| Model key | T4s used | Planned static requests |
|---|---:|---:|
| `qwen15b` | 1 | 713 |
| `llama3b` | 1 | 713 |
| `qwen7b` | 2 | 713 |

1. Start with the default five-request batch for Qwen 1.5B. Run the
   configuration, collection and export cells in order. The collection cell
   checks all 713 prompt tokenizations and a synthetic log-probability probe
   before submitting the batch. Set `COLLECT = False` for a preflight-only run.
2. After a verified batch, increase `REQUEST_LIMIT` to 100 and keep
   `BUDGET_SECONDS = 1200`. Rerun the configuration and collection cells.
   The ledger skips occupied requests. Run one model at a time.
3. Export and download the ZIP before ending the session or switching models.
   To resume in a new session, attach only the latest ZIP for the selected
   model as a private Kaggle input, set `START_FRESH = False`, and enter the
   exact ZIP filename in `CHECKPOINT_FILENAME`.
4. For Llama 3B, enable your authorized `HF_TOKEN` in Kaggle Secrets.

The completed Qwen 14B AWQ fallback has its own saved evidence. This notebook
collects the three small models. The time budget applies to request dispatch.
Model startup, tokenization checks and finishing the last request can add time.
"""

RECOVERY_INTRO = """# UQRoute-TC held-out recovery on Kaggle T4

Keep this notebook private. Select **GPU T4 ×2** and turn on Internet.
Each request asks a small model for its next tool call after a simulated tool fault.

| Model key | T4s used | Planned post-fault requests |
|---|---:|---:|
| `qwen15b` | 1 | 324 |
| `llama3b` | 1 | 348 |
| `qwen7b` | 2 | 348 |

1. Run the configuration, collection and export cells in order. The first
   batch collects up to 25 Qwen 1.5B responses after the GPU and tokenizer
   checks. The runner reports progress every 25 responses.
2. Download the ZIP from **Output → /kaggle/working**. Continue in the same
   session by keeping the options that identify your ledger and increasing
   `REQUEST_LIMIT`. Export the latest ZIP before ending the session.
3. In a new session, attach the latest ZIP for the selected model as a private
   Kaggle input. Set `START_FRESH = False` and enter its exact filename in
   `CHECKPOINT_FILENAME`. The import verifies the evidence before resuming.
4. Switch models only after exporting. Llama 3B uses your authorized
   `HF_TOKEN` from Kaggle Secrets. Start each new model with a blank
   `CHECKPOINT_FILENAME` and `START_FRESH = True`.

The matched Qwen 14B AWQ fallback runs use the verified small-model recovery
exports to determine their request sets.
"""

KAGGLE_CONFIG = CONFIG.replace("COLLECT = True", "COLLECT = False").replace(
    "REQUEST_LIMIT = 100", "REQUEST_LIMIT = 5"
).replace("BUDGET_SECONDS = 1200", "BUDGET_SECONDS = 300") + (
    "START_FRESH = False  # True for a new ledger without an imported ZIP\n"
    'CHECKPOINT_FILENAME = ""  # Exact ZIP filename from your private input\n'
)

WORKING = """TARGET_GPU = "T4" if MODEL_KEY == "qwen14b_awq" else "L4"
assert MODEL_KEY in MANIFESTS, "Select a model from the configuration cell."
assert 1 <= REQUEST_LIMIT <= MAX_REQUEST_LIMIT and 1 <= BUDGET_SECONDS <= MAX_BUDGET_SECONDS
assert CURRENT_QUOTA.strip(), "Enter the displayed quota or 'not displayed'."
if START_FRESH and CHECKPOINT_FILENAME:
    raise ValueError("Choose a fresh start or a checkpoint import.")
gpu = subprocess.run(["nvidia-smi", "--query-gpu=uuid,name", "--format=csv,noheader"],
                     capture_output=True, text=True, check=True)
matching = [line.split(",", 1)[0].strip() for line in gpu.stdout.splitlines()
            if re.search(r"\\b" + TARGET_GPU + r"\\b", line)]
if not matching:
    raise RuntimeError(f"Select a Kaggle accelerator that provides {TARGET_GPU}.")
WORKSPACE = Path("/kaggle/working/uqroute_held_out_v1")
ROOT = (WORKSPACE / "fresh" if START_FRESH else WORKSPACE) / MODEL_KEY
LEDGER = ROOT / "static" / MODEL_KEY
if (LEDGER / ".writer.lock").exists():
    raise RuntimeError("A prior writer lock is present. Preserve the working folder for review.")
"""

RESTORE = """plan = project / "static" / MODEL_KEY
if not ROOT.exists() and CHECKPOINT_FILENAME:
    if Path(CHECKPOINT_FILENAME).name != CHECKPOINT_FILENAME:
        raise ValueError("Enter the checkpoint filename without a directory.")
    matches = [path for path in Path("/kaggle/input").rglob("*.zip")
               if path.name == CHECKPOINT_FILENAME]
    if not matches:
        matches = [path.parent for path in Path("/kaggle/input").rglob("export_file_hashes.json")
                   if (path.parent / "static" / MODEL_KEY / "binding.json").is_file()]
        if len(matches) == 1:
            print("Kaggle unpacked the ZIP; verifying the attached checkpoint folder.")
    if len(matches) != 1:
        raise RuntimeError("Attach exactly one private input containing the chosen checkpoint.")
    import_env = os.environ | {"PYTHONPATH": str(project / "src")}
    subprocess.run([sys.executable, "-m", "tools.held_out_evaluation_v1.kaggle_resume",
                    "--archive", str(matches[0]), "--output", str(ROOT), "--plan", str(plan),
                    "--manifest-sha256", MANIFESTS[MODEL_KEY]], cwd=project,
                   env=import_env, check=True)
if not START_FRESH and not LEDGER.is_dir():
    raise RuntimeError("Set START_FRESH to True or attach the latest checkpoint ZIP.")
"""


def build(plans, output, *, kaggle_t4_fp16=False, postfault_small=False):
    unpack_start = COLLECT.index("payload = base64.b64decode")
    install_start = COLLECT.index("venv = Path(")
    headers = COLLECT.split("from google.colab import drive", 1)[0]
    unpack = COLLECT[unpack_start:install_start].replace('"/content/', '"/tmp/')
    run = COLLECT[install_start:].replace('"/content/', '"/tmp/')
    run = run.replace(
        "env = os.environ.copy()", 'env = os.environ | {"CUDA_VISIBLE_DEVICES": matching[0]}'
    )
    run = run.replace(
        '    from google.colab import userdata\n\n    env["HF_TOKEN"] = userdata.get("HF_TOKEN")',
        "    from kaggle_secrets import UserSecretsClient\n\n"
        '    env["HF_TOKEN"] = UserSecretsClient().get_secret("HF_TOKEN")',
    )
    run = run.replace(
        '"--output", str(LEDGER), "--quota", CURRENT_QUOTA,',
        '"--output", str(LEDGER), "--quota", CURRENT_QUOTA,\n'
        '        "--runtime-provider", "kaggle",',
    )
    export = EXPORT.replace(
        "from google.colab import files", "from IPython.display import FileLink, display"
    )
    export = export.replace(
        '"Saved {path.name} on Drive with {len(index)} verified files."',
        '"Saved {path} with {len(index)} verified files."',
    )
    export = export.replace(
        "files.download(str(path))", 'display(FileLink(str(path.relative_to("/kaggle/working"))))'
    )
    sources = (
        *SOURCE_FILES,
        "tools/held_out_evaluation_v1/score_static.py",
        "tools/held_out_evaluation_v1/kaggle_resume.py",
    )
    intro, config, working, restore = INTRO, KAGGLE_CONFIG, WORKING, RESTORE
    model_keys = None
    if kaggle_t4_fp16 or postfault_small:
        amendment_path = KAGGLE_T4_RECOVERY_AMENDMENT if postfault_small else KAGGLE_T4_AMENDMENT
        amendment = read_json(REPO / amendment_path)
        ranks = amendment["tensor_parallel_sizes"]
        model_keys = tuple(ranks)
        sources += (amendment_path,)
        intro = T4_INTRO
        config = config.replace(CONFIG.splitlines()[0], 'MODEL_KEY = "qwen15b"')
        config = config.replace("COLLECT = False", "COLLECT = True")
        config = config.replace("BUDGET_SECONDS = 300", "BUDGET_SECONDS = 1200")
        config = config.replace("START_FRESH = False", "START_FRESH = True")
        working = working.replace(
            'TARGET_GPU = "T4" if MODEL_KEY == "qwen14b_awq" else "L4"', 'TARGET_GPU = "T4"'
        ).replace(
            "if not matching:", f"TP = {ranks!r}[MODEL_KEY]\nif len(matching) < TP:"
        ).replace(
            'a Kaggle accelerator that provides {TARGET_GPU}.', 'Kaggle GPU T4 ×2.'
        ).replace(
            "/kaggle/working/uqroute_held_out_v1",
            "/kaggle/working/uqroute_held_out_static_t4_fp16_v1",
        )
        run = run.replace("matching[0]", '",".join(matching[:TP])').replace(
            '"--runtime-provider", "kaggle",',
            '"--runtime-provider", "kaggle", "--kaggle-t4-fp16",',
        )
        restore = restore.replace(
            '"--manifest-sha256", MANIFESTS[MODEL_KEY]],',
            '"--manifest-sha256", MANIFESTS[MODEL_KEY], "--kaggle-t4-fp16"],',
        )
    if postfault_small:
        stage = "postfault_small"
        bindings = {}
        for key, count in (("qwen15b", 324), ("llama3b", 348), ("qwen7b", 348)):
            bindings[key] = (plans / key / stage, amendment["manifest_sha256"][key], count)
        collect = headers + working + unpack + restore + run
        collect = collect.replace('/ "static" / MODEL_KEY', f'/ "{stage}" / MODEL_KEY')
        collect = collect.replace(
            "uqroute_held_out_static_t4_fp16_v1", "uqroute_held_out_recovery_t4_fp16_v1"
        )
        export = export.replace(
            'path = ROOT / ("uqroute_heldout_static_"',
            'path = Path("/kaggle/working") / ("uqroute_postfault_small_"',
        )
        config = config.replace("REQUEST_LIMIT = 5", "REQUEST_LIMIT = 25")
        return write_bound_notebook(
            output, sources, RECOVERY_INTRO, config, collect, export, stage=stage, bindings=bindings
        )
    return write_notebook(
        plans,
        output,
        sources,
        intro,
        config,
        headers + working + unpack + restore + run,
        export,
        model_keys=model_keys,
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--plans", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    profiles = cli.add_mutually_exclusive_group()
    profiles.add_argument("--kaggle-t4-fp16", action="store_true")
    profiles.add_argument("--postfault-small", action="store_true")
    args = cli.parse_args()
    size = build(
        args.plans, args.output, kaggle_t4_fp16=args.kaggle_t4_fp16,
        postfault_small=args.postfault_small,
    )
    print(f"Verified Kaggle bundle bytes: {size}")


if __name__ == "__main__":
    main()
