# Modal smoke and development runner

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
with a SHA-256 sidecar.

## Amendment 6 development collection

Run from the repository root in Windows Git Bash using the same committed
checkout for the original run and resumes. The runner validates the checked-in
Amendment 6 manifest and its sidecar, then checks the selected profiles against
the saved smoke reports. It uses the frozen BFCL development wheel for both
pairs. Pair A also uses the pinned ToolMisuseBench evaluator and development
dataset. The Modal image includes Git to unpack the pinned ToolMisuseBench
bundle, and the run summary records its version. Stage these inputs once. If the volume already contains a verified
input at the listed path, skip its upload.

```bash
mkdir -p inputs/amendment6
python -m pip download --no-deps --only-binary=:all: --dest inputs/amendment6 bfcl-eval==2026.3.23
MSYS_NO_PATHCONV=1 python -m modal volume put uqroute \
  inputs/amendment6/bfcl_eval-2026.3.23-py3-none-any.whl \
  /inputs/bfcl_eval-2026.3.23-py3-none-any.whl

git clone --no-checkout https://github.com/akgitrepos/toolmisusebench.git inputs/amendment6/evaluator
git -C inputs/amendment6/evaluator branch uqroute-pinned b6ee3412f98d2058ee487e182a72b26c58046d51
git -C inputs/amendment6/evaluator bundle create ../toolmisusebench.bundle refs/heads/uqroute-pinned
curl -fL https://huggingface.co/datasets/sigdelakshey/ToolMisuseBench/resolve/98eb28718b0393e029088ce80604c48807216de4/data/v0_2_large/dev.jsonl -o inputs/amendment6/dev.jsonl
MSYS_NO_PATHCONV=1 python -m modal volume put uqroute \
  inputs/amendment6/toolmisusebench.bundle /inputs/toolmisusebench.bundle
MSYS_NO_PATHCONV=1 python -m modal volume put uqroute \
  inputs/amendment6/dev.jsonl /inputs/toolmisusebench-data/dev.jsonl
```

Start one pair at a time. The same command resumes a partial run and skips
saved request keys after verifying their bindings and evidence. On a binding
change, an earlier attempt with no saved calls or infrastructure failures is
archived to `<pair>.attempt<N>/` and a fresh run starts. Attempts with saved
calls or infrastructure failures require their original binding. Each pair
uses one A100-80GB container. Each BFCL phase serves the small model, then
the fallback, then the small model for continuation after successful
recovery. Only one server is active at a time. ToolMisuseBench original
uses the small model for development initial calls and retries.

```bash
python -m modal run tools/modal_runner/app.py --step dev --pair A
python -m modal run tools/modal_runner/app.py --step dev --pair B

# Resume an interrupted or session-paused pair with its original command.
python -m modal run tools/modal_runner/app.py --step dev --pair A
# For Pair B, use --pair B.
```

A run commits its volume about every five minutes and on handled exits.
The function timeout is four hours. The runner pauses early enough to
shut down the server and save the ledger. `gpu-budget.json` tracks
cumulative GPU wall time for the pair. `budget_stop` means the pair's
1.25× development-only limit has been reached. The projection charges four
small-model and two fallback starts for the possible transient and persistent
BFCL phases. The run summary records the development projection and the
combined development-and-evaluation projection separately. The saved run
reports the budget stop and stays incomplete. A repeat command preserves the accumulated budget. Use one
invocation per pair at a time to avoid competing writes to its volume
directory.

Download the pair output directories, including the raw calls, report,
arm records, and SHA-256 sidecars. From the repo root:

```bash
mkdir -p outputs/amendment6/dev
MSYS_NO_PATHCONV=1 python -m modal volume get uqroute /outputs/amendment6/dev/A ./outputs/amendment6/dev/A
MSYS_NO_PATHCONV=1 python -m modal volume get uqroute /outputs/amendment6/dev/B ./outputs/amendment6/dev/B
```

Fit the registered 25% cutoffs locally on CPU. The command verifies the
completed run and its saved request evidence, fits each retained arm from
development-only inputs, and writes
`docs/evidence/amendment6/cutoff/<arm>.json` and its SHA-256 sidecar.
Protocol-stopped arms do not get a cutoff.

```bash
python -m tools.modal_runner.fit_dev_cutoffs --pair A --input outputs/amendment6/dev/A
python -m tools.modal_runner.fit_dev_cutoffs --pair B --input outputs/amendment6/dev/B
```

## Amendment 6 held-out evaluation

Evaluation never fits anything. It runs only after the pair's cutoffs are
committed and tagged `freeze-cutoff-pair-a` (or `-b`). Before any GPU is
allocated, the local command checks that the tag exists, is an ancestor of
`HEAD`, and that `docs/evidence/amendment6/cutoff` and
`docs/evidence/amendment6/dev/<pair>` are unchanged since the tag with no
local edits. Inside the container it verifies every cutoff against the
committed development run, refuses any development case ID, and uses the
BFCL fault setting frozen in development. Server order is small → fallback →
small continuation, one server at a time. ToolMisuseBench uses the frozen
study's small and fallback records and its analysis.

Stage the pinned ToolMisuseBench held-out file once (Pair A only):

```bash
curl -fL https://huggingface.co/datasets/sigdelakshey/ToolMisuseBench/resolve/98eb28718b0393e029088ce80604c48807216de4/data/v0_2_large/test_public.jsonl -o inputs/amendment6/test_public.jsonl
sha256sum inputs/amendment6/test_public.jsonl   # 12c5e1e93926f4089dfc8d0c60cea53b556057360562375510744858fc6f1161
MSYS_NO_PATHCONV=1 python -m modal volume put uqroute \
  inputs/amendment6/test_public.jsonl /inputs/toolmisusebench-data/test_public.jsonl
```

Run one pair at a time. The same command resumes without resending saved requests.

```bash
python -m modal run tools/modal_runner/app.py --step eval --pair A
python -m modal run tools/modal_runner/app.py --step eval --pair B
```

The budget guard stops cleanly at 1.25× the pair's held-out projection
(Amendment 6 rule, two small and one fallback server starts).

Download with `--force` (Modal's Windows download needs it) into the parent folder:

```bash
mkdir -p outputs/amendment6/eval
MSYS_NO_PATHCONV=1 python -m modal volume get --force uqroute /outputs/amendment6/eval/A ./outputs/amendment6/eval/
```

Outputs: `bfcl-rows.json`, `bfcl-summary.json` (registered fault-macro rates
and paired group-bootstrap intervals), and for Pair A
`toolmisusebench-records.json` and `toolmisusebench-summary.json`, each with a
SHA-256 sidecar, plus `run-summary.json` and the raw `calls/`.

Re-score on CPU from the saved calls (no GPU, no model requests). It fails
if any recomputed output differs from the saved one. For Pair A, copy the
held-out file to `inputs/amendment6/toolmisusebench-data/test_public.jsonl` first.

```bash
PYTHONPATH=".;src" python -m tools.modal_runner.replay_eval --pair A --input outputs/amendment6/eval/A
```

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

## N1 error-message ablation (`stripped`)

Registered in `docs/research_track_v1/N1_ERROR_MESSAGE_ABLATION_PREREG.md` (tag `prereg-n1`).
Only the `stripped` condition sends requests: Pair A profiles, the Pair A frozen fault
setting, and the feedback `Tool execution error. Propose one recovery call.` Initial
requests are copied (verified) from the Pair A runs, never re-sent. `n1-dev` refuses to
run without the `prereg-n1` tag and a committed `docs/evidence/n1/allocation.json` whose
remaining budget covers pending registered work plus the N1 projection.

```bash
python -m modal run tools/modal_runner/app.py --step n1-dev
mkdir -p outputs/n1
MSYS_NO_PATHCONV=1 python -m modal volume get --force uqroute /outputs/n1/dev ./outputs/n1/
PYTHONPATH=".;src" python -m tools.modal_runner.fit_n1_cutoff --input outputs/n1/dev
# commit docs/evidence/n1/cutoff and tag freeze-cutoff-n1, then:
python -m modal run tools/modal_runner/app.py --step n1-eval
```

## Amendment 7: stronger fallback (Pair C)

Registered in `docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_7_STRONGER_FALLBACK.md` (tag
`prereg-amendment-7`). After the smoke (`--step smoke --model qwen72b`) and the committed
allocation:

```bash
python -m modal run tools/modal_runner/app.py --step c-eval
mkdir -p outputs/amendment7/eval
MSYS_NO_PATHCONV=1 python -m modal volume get --force uqroute /outputs/amendment7/eval/C ./outputs/amendment7/eval/
python -m tools.modal_runner.package_eval outputs/amendment7/eval/C docs/evidence/amendment7/eval/C C
```

CPU replay from the extracted calls zip: `python -m tools.modal_runner.replay_eval --pair C --input <dir>`.

## Amendment 9: a fault that a re-send cannot pass

Registered in `docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_9_CHANGED_CALL.md` (tag
`prereg-amendment-9`). Commit `docs/evidence/amendment9/allocation.json` first. Then the
development check (pipeline only; it stops the amendment only if a server fails or more than half
of the retries are unparsed):

```bash
python -m modal run tools/modal_runner/app.py --step a9-dev
mkdir -p outputs/amendment9
MSYS_NO_PATHCONV=1 python -m modal volume get --force uqroute /outputs/amendment9/dev ./outputs/amendment9/
python -m tools.modal_runner.package_eval outputs/amendment9/dev docs/evidence/amendment9/dev A9-dev
```

Commit the development evidence, then the held-out run:

```bash
python -m modal run tools/modal_runner/app.py --step a9-eval
MSYS_NO_PATHCONV=1 python -m modal volume get --force uqroute /outputs/amendment9/eval ./outputs/amendment9/
python -m tools.modal_runner.package_eval outputs/amendment9/eval docs/evidence/amendment9/eval A9
```

## Amendment 10: an interface change whose repair the error does not state

Registered in `docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_10_UNSTATED_CHANGE.md` (tag
`prereg-amendment-10`). Same steps as Amendment 9 with `a10` in place of `a9`:

```bash
python -m modal run tools/modal_runner/app.py --step a10-dev
mkdir -p outputs/amendment10
MSYS_NO_PATHCONV=1 python -m modal volume get --force uqroute /outputs/amendment10/dev ./outputs/amendment10/
python -m tools.modal_runner.package_eval outputs/amendment10/dev docs/evidence/amendment10/dev A10-dev
# commit the development evidence, then:
python -m modal run tools/modal_runner/app.py --step a10-eval
MSYS_NO_PATHCONV=1 python -m modal volume get --force uqroute /outputs/amendment10/eval ./outputs/amendment10/
python -m tools.modal_runner.package_eval outputs/amendment10/eval docs/evidence/amendment10/eval A10
```


## Amendment 11: a fallback that re-plans without the small model's call

Registered in `docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_11_REPLAN_FALLBACK.md` (tag
`prereg-amendment-11`). Only Qwen3-32B-AWQ is served: one `replan` request per case with the
first-call messages; the small model's calls are copied from the saved Pair A run.

```bash
python -m modal run tools/modal_runner/app.py --step a11-dev
mkdir -p outputs/amendment11
MSYS_NO_PATHCONV=1 python -m modal volume get --force uqroute /outputs/amendment11/dev ./outputs/amendment11/
python -m tools.modal_runner.package_eval outputs/amendment11/dev docs/evidence/amendment11/dev A11-dev
# commit the development evidence and the registered analysis, then:
python -m modal run tools/modal_runner/app.py --step a11-eval
MSYS_NO_PATHCONV=1 python -m modal volume get --force uqroute /outputs/amendment11/eval ./outputs/amendment11/
python -m tools.modal_runner.package_eval outputs/amendment11/eval docs/evidence/amendment11/eval A11
```
