# Amendment 4 Modal smoke runner

From the repository root, install the package and Modal CLI in the same
environment, then authenticate to the intended Modal workspace.

On Windows Git Bash, run from the repo root with `python -m modal run ...`.

```bash
python -m pip install -e . modal
modal setup
```

Create the `uqroute` Volume if it does not exist and create the
`uqroute-hf-token` Secret in that workspace with the `HF_TOKEN` key.
Use a token with read access to the pinned Llama and Gemma checkpoints.
Qwen downloads use public access. Export the registered development catalog
with `tools.bfcl_recovery_v1.amendment2_catalog` if needed, then upload it.
Replace the local filename below with its actual path.

```bash
modal volume create uqroute
modal volume put uqroute development-prompts.json /inputs/development-prompts.json
modal run tools/modal_runner/app.py --model qwen8b
modal run tools/modal_runner/app.py --model qwen32b
modal volume get uqroute /outputs/amendment4/ ./outputs/amendment4/
```

Run the primary Pair B profiles in the same way with `--model llama8b` and
`--model gemma27b`. Run `qwen14b` or `gemma12b` only after the respective
primary fallback has a recorded smoke failure. Run one command at a time.
Each command downloads or reuses its pinned checkpoint on CPU before
starting the GPU function. The weights cache lives in `/vol/hf`. The GPU
function uses the local cache and checks the GPU and development catalog
before inference.

Each smoke writes `<model>-smoke.json`, `<model>-smoke.json.sha256`, and
`<model>-smoke.log` in `/vol/outputs/amendment4/`. Re-run an interrupted
smoke with the same checkout and inputs to resume from the checkpoint.
A rerun of a failed smoke archives the prior report, checksum, and log as
`<model>-smoke.attempt<N>.*` before starting over. A passing report is
preserved. If a failed preflight finds an incomplete checkpoint, it
preserves it and writes `<model>-smoke.preflight-failure.json` separately.

Under [Amendment 5](../../docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_5_GEMMA_ROLE_MERGE.md),
rerun `gemma27b` with role merging after the Amendment 4 template error.
Keep the archived report as evidence and use the fresh smoke report to
resolve Pair B. The archived template error does not qualify for the
`gemma12b` backup.

Create a local `allocation.json` with integer
`modal_remaining_quota_seconds` and non-empty `availability_evidence` that
records how the remaining Modal budget was determined. After collecting
the completed reports, resolve the manifest with the actual report
paths, including any failed primary fallback and its backup report:

```bash
python -m tools.bfcl_recovery_v1.amendment2_manifest --amendment-4 \
  --allocation allocation.json \
  --report outputs/amendment4/qwen8b-smoke.json \
  --report outputs/amendment4/qwen32b-smoke.json \
  --report outputs/amendment4/llama8b-smoke.json \
  --report outputs/amendment4/gemma27b-smoke.json
```

The default output is `docs/evidence/amendment4_preflight_manifest.json`
with a SHA-256 sidecar. The runner currently implements smoke only.
The development and evaluation steps are reserved for later implementation.

## Cost and spend

At Modal's published rates, the A100-80GB is about $2.50 per GPU-hour,
and 8 CPU cores plus 64 GiB of RAM bring the estimated rate to about
$3.39 per hour for the requested GPU container. A 10-minute smoke costs
about $0.56 in GPU-container compute, and the one-hour function timeout
corresponds to about $3.39. Four hours are about $13.55 and eight hours
are about $27.09 before credits. CPU downloads, storage, and applicable
network charges are separate. Check current rates before running.
[Modal pricing](https://modal.com/pricing)

In the Modal dashboard, open the workspace's **Settings → Usage & Billing**
to review current spend, credits, and usage limits. The **Apps** view
shows how long the `uqroute-tc` runs took. [Modal billing](https://modal.com/docs/guide/billing)
