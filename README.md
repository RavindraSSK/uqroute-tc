# UQRoute-TC

**Uncertainty-Gated Routing and Recovery for Reliable Tool Calling**

> **Reproduce the paper's numbers:** `python -m tools.reproduce` (CPU, about two minutes). See [`REPRODUCE.md`](REPRODUCE.md).

## Project overview

UQRoute-TC studies whether a language model can recognize when its proposed tool call may be unreliable. Tool-calling models must select the correct tool and generate valid arguments, but changes to instructions, tool descriptions, schemas, observations, or runtime responses can cause incorrect calls even when the model appears confident.

The system uses a smaller model for the first attempt. It accepts the call when uncertainty is low and sends uncertain requests to a stronger fallback model. Recovery after an observed runtime fault is evaluated separately. Using the official RobustBench-TC release, the project measures whether uncertainty-based routing improves reliability enough to justify the additional inference cost.

The models remain frozen, and the project does not train a separate routing classifier.

## Workflow

1. A principal model generates a structured tool call.
2. The system calculates uncertainty from token probabilities or repeated generations.
3. A low-uncertainty call is accepted; an uncertain request is sent to the fallback model.
4. Runtime faults receive a separate, bounded recovery evaluation.

## Benchmark and scope

The study uses the official [RobustBench-TC release](https://github.com/WillChow66/robustbench-tc-release) pinned at `d5d03180de41eb30a6c796d04a9bfbd9dad85c1d`.

| Population | Rows | Base-task groups | Use |
|---|---:|---:|---|
| Clean-anchored population | 2,477 | 199 | Primary evaluation |
| Complete single-turn population | 2,527 | 248 | Sensitivity analysis |
| Runtime-generated Transition predictions | 1,194 | 199 | Post-fault recovery |

The benchmark README reports 3,721 predictions per model. That is not a row count: 2,527 static single-turn records plus 1,194 runtime-generated Transition predictions. See [`docs/PROTOCOL.md`](docs/PROTOCOL.md) §4.

The benchmark clone, model weights, credentials, and raw inference archives are kept outside
this repository.

## Reproduction and split

The Llama 3B clean run scored 102/199 against the seeded leaderboard's 103/199.
We accepted the one-case difference for the feasibility gate after seeing the
result; it is a near reproduction, not an exact match. The [grouped split](docs/splits/group_split_v1.json)
keeps all variants of a task together. See the [protocol](docs/PROTOCOL.md) for
the method and [progress record](docs/PROGRESS.md) for measured results.

## Held-out results

The [results summary](docs/research_track_v1/HELD_OUT_RESULTS_V1.md) covers 2,852
static responses and 1,020 matched recovery episodes after simulated faults. The
[aggregate metrics](docs/evidence/held_out_summary_metrics_v1.json) include the
paired estimates and risk–coverage points used in the figures. After installing
the analysis dependencies, regenerate the figures and tables on CPU:

```bash
python -m tools.held_out_evaluation_v1.render_results docs/evidence/held_out_summary_metrics_v1.json outputs/held_out_figures
```

Run the core and held-out workflow tests together with
`pytest -q tests tools/held_out_evaluation_v1`. The development audit suites
under `tools/development_audits` run one subdirectory per pytest process.

## ToolMisuseBench recovery extension

The [structured-feedback experiment](docs/research_track_v1/TOOLMISUSEBENCH_STRUCTURED_FEEDBACK_V1.md)
measures executable recovery on 120 sandbox tasks. The structured Qwen 7B retry
completed 61 tasks, compared with 80 using the original prompt. The
original-prompt gate and deterministic repair each completed 87 tasks. The
gate required 30 fallback calls.

## Demo: replay of verified held-out decisions

Run the CPU-only demo locally with Docker Compose.

```bash
docker-compose up --build
```

Open [http://localhost:8000](http://localhost:8000). Pick a featured example
or choose a case, fault, and prompt arm under **Explore any episode**. Press
**Play decision** to reveal the tool error, saved Qwen 7B retry, cutoff check,
chosen route, and outcome in order. Changing the selection clears the
displayed decision. The cost comparison, episode details, and policy table appear
after playback. **Recovery cost comparison** uses the selected arm's verified
7B retry and 14B call counts. Adjust the illustrative per-request prices to see
estimated post-fault model cost and cost per recovered turn.
The episode also shows the cached Qwen 14B response evaluated under
always-fallback and the recorded recovery outcome for each of the five
episode policies.
The policy table compares recoveries, full-conversation completions, and
fallback calls for the selected arm. The page reads cached decisions without
model weights, GPUs, API keys, or paid services.

### Try a weather question

Open **Try a question** from the replay page or go to
[http://localhost:8000/try](http://localhost:8000/try). Type
“What's the weather tomorrow in St. Louis?” and run it with **Simulate a
tool error** off, then on. Sample mode uses a fictional forecast and an
illustrative retry score. It supports weather for today or tomorrow in
St. Louis, MO.

Live weather mode requires two reachable, OpenAI-compatible model servers
serving `Qwen/Qwen2.5-7B-Instruct` and `Qwen/Qwen2.5-14B-Instruct-AWQ`.
Set `UQROUTE_WEATHER_7B_URL` and `UQROUTE_WEATHER_14B_URL` to the servers'
full `/v1/chat/completions` URLs. Set `UQROUTE_WEATHER_CUTOFF` to a cutoff
selected for this weather prompt and serving setup. The 7B server must
return generated-token log probabilities for the retry. The Docker
container uses the National Weather Service for forecast data. Sample
and live weather runs are separate from the cached BFCL evaluation.

| Endpoint | Returns |
|---|---|
| `GET /api/cases` | Case IDs, faults, prompt arms, and archive provenance |
| `GET /api/cases/{case_id}/episodes/{fault}?arm=original` | Cached model responses, the gate decision, and episode policy outcomes |
| `GET /api/policies/{arm}` | The recorded totals for each policy in the selected arm |
| `GET /api/try` | Whether live weather mode is configured |
| `POST /api/try` | Weather question trace and forecast or error |

The [snapshot](app/data/bfcl_replay.json.gz) covers all 78 held-out cases
and both arms, including authorization controls and records in which the initial
call did not reach the injected fault. At startup the service checks the
[SHA-256 sidecar](app/data/bfcl_replay.json.gz.sha256) for both the gzip file
and the decompressed JSON. The case catalog exposes the latter as
`provenance.snapshot_json_sha256`. The exporter checks the source archive
against the [committed BFCL evidence](docs/evidence/bfcl_evaluation_v1.json).

To verify reproduction across zlib versions, compare the hash of the
decompressed JSON with the `bfcl_replay.json` line in the sidecar.

```bash
python app/export_replay.py /path/to/uqroute_bfcl_evaluation.zip
gzip -dc app/data/bfcl_replay.json.gz | sha256sum
```

For a local run without Docker, install the demo dependencies and start Uvicorn.

```bash
python -m pip install -r app/requirements.txt
python -m uvicorn app.main:app
```

With the demo dependencies installed, run the endpoint tests separately.

```bash
python -m pip install httpx pytest
python -m pytest tests/unit/test_recovery_demo.py
```

## Setup

UQRoute-TC supports Python 3.10 through 3.13.

```bash
git clone https://github.com/RavindraSSK/uqroute-tc.git
cd uqroute-tc
python -m venv .venv

# Windows Git Bash
source .venv/Scripts/activate

# macOS or Linux
# source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -e ".[analysis,client,dev]"
ruff check .
pytest -q
```

## Documentation

- [Project description and tasks](docs/PROJECT_TASKS.md)
- [Evaluation protocol](docs/PROTOCOL.md)
- [Technical progress](docs/PROGRESS.md)
- [Weekly timeline](docs/WEEKLY_TIMELINE.md)
- [Literature evidence matrix](docs/literature/EVIDENCE_MATRIX.md)

## Expected outcome

The final package will include a reproducible routing toolkit, experiment records, failure analysis, capstone report, presentation, and a submission-ready research paper. Submission will follow after the results and claims are verified. Publication acceptance depends on external peer review.
