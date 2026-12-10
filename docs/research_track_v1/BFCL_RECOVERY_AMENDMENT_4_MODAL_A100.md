# BFCL recovery Amendment 4 · Modal A100-80GB

This amendment is made before any benchmark collection for the registered
new model pairs. No development or evaluation outputs exist for these pairs.
The preceding registration is [Amendment 3](BFCL_RECOVERY_AMENDMENT_3_NRP_A10.md),
tagged `prereg-amendment-3` at `8c9e71e`. Earlier evidence remains on record.

The NRP namespace `trace-ai` has zero A100 and H100 quota. A10 nodes were
contended, and the first A10 attempt failed at `model_load` with low
available host RAM. The next attempt was cancelled before GPU assignment.
The Kaggle queue stalled for more than 11 hours. See the
[Amendment 3 A10 smoke log](https://github.com/RavindraSSK/uqroute-tc/blob/798758e50fa1777826c1403eb83d616961c821fa/docs/research_track_v1/AMENDMENT_3_A10_SMOKE_LOG.md).

## Hardware and model profiles

All future smoke, development, and held-out GPU runs for Pairs A and B use
Modal with one `A100-80GB` GPU, 8 CPU cores, and 64 GiB of host RAM per
run. This supersedes the Amendment 3 A10 profile and the previous
NRP/Kaggle serving contingencies. Freeze the smoke-verified profile for
each model role before collection and use it across both splits. Record
fallback precision separately.

| Pair | Small model | Primary fallback | Backup after a recorded primary fallback smoke failure |
| --- | --- | --- | --- |
| A | Qwen3-8B · FP16 | Qwen3-32B-AWQ · FP16 | Qwen3-14B-AWQ · FP16 |
| B | Llama-3.1-8B-Instruct · FP16 | Gemma-3-27B-it · BF16 | Gemma-3-12B-it · FP16 |

Qwen3-32B-AWQ and Gemma-3-27B-it reuse the Amendment 2 A100 model settings.
Qwen3-8B, Llama-3.1-8B-Instruct, Qwen3-14B-AWQ, and Gemma-3-12B-it did not
have A100 profiles. Their new Modal profiles retain their checkpoint and
tokenizer revisions and FP16 precision. Each Modal profile uses
`--tensor-parallel-size 1`, the registered `--gpu-memory-utilization 0.88`,
and engine-default attention and scheduling. Requests are still sent one
at a time. The runner uses the same Docker Hub index digest as the
[Amendment 3 jobs](../../infra/nrp/amendment3-small-smoke-job.yaml).

## Unchanged measurement settings

| Setting | Registered value |
| --- | --- |
| Engine and context | vLLM 0.30.0, `max_model_len=8192` |
| Sampling | `temperature=0.01`, `top_p=0.8`, `top_k=20`, `repetition_penalty=1.05`, `seed=42`, `max_tokens=256`, top-5 logprobs |
| Development catalog SHA-256 | `72737945324ba36a79f905a59aae9ddbf706f2ca2317e9d4a170fbe882e30ca4` |
| Model pairs and revisions | Pair A and Pair B as listed above, with their registered primary and backup checkpoints |
| Arms | Primary `A.BFCL.original`. Secondary `A.BFCL.structured`, `A.ToolMisuseBench.original`, and `B.BFCL.original`. |
| Cutoff | Fit on development data only. Refer the top 25% of usable, scored development retries under the registered rule, then freeze before evaluation. |
| Control and intervals | Matched-random control, with 2,000 paired group-bootstrap draws and the registered seed. |
| Quota-only arm drop order | Keep `A.BFCL.original` always. Drop `A.BFCL.structured` first, then `A.ToolMisuseBench.original`, then `B.BFCL.original`. |

Splits, faults, probe selection, endpoint definitions, metrics, and
reporting rules follow [Amendment 2](BFCL_RECOVERY_AMENDMENT_2_NEW_PAIRS.md).
Qwen thinking remains disabled. Smoke includes the synthetic schema and
the longest rendered prompts from the two frozen development panels,
with Gemma-3-12B-it subject to its registered output validity checks.
No held-out prompts are used during smoke.

The unchanged quota rule applies to the aggregate Modal projection for
the retained arms against the recorded remaining Modal GPU-time budget.
Record quota-driven drops before collection. Drop decisions use only
compute feasibility. Use the primary fallback if its smoke passes, even
if the aggregate budget requires dropping a secondary arm. Expected GPU
time is about 4 A100-hours, with about 8 A100-hours in the worst case.
These are planning estimates. Record the actual remaining budget in the
allocation input before resolving the manifest.

See the [Modal runbook](../../tools/modal_runner/README.md) for staging,
smoke commands, spend checks, and manifest generation.
