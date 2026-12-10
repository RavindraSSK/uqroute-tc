# BFCL recovery Amendment 3 · hardware profiles

This amendment supersedes the serving hardware and hardware contingencies in
[Amendment 2](BFCL_RECOVERY_AMENDMENT_2_NEW_PAIRS.md) for the Amendment 3 runs.
Model revisions, prompts, split IDs, cutoffs, metrics, and the quota-only arm
drop order follow Amendment 2.

| Role | Primary profile | Registered contingency |
| --- | --- | --- |
| Pair A small · Qwen3-8B | One NVIDIA A10 (24 GB) in NRP `trace-ai`, FP16, TP=1 | Kaggle T4 ×2, FP16, TP=2, after a recorded A10 smoke failure |
| Pair B small · Llama-3.1-8B-Instruct | One NVIDIA A10 (24 GB) in NRP `trace-ai`, FP16, TP=1 | Kaggle T4 ×2, FP16, TP=2, after a recorded A10 smoke failure |
| Pair A fallback | Qwen3-32B-AWQ on Kaggle T4 ×2, FP16, TP=2 | Qwen3-14B-AWQ on Kaggle T4 ×2, FP16, TP=2, after the registered 32B smoke failure, including quota-stage failure |
| Pair B fallback | Gemma-3-12B-it on Kaggle T4 ×2, FP16, TP=2 | Stop and record the outcome if the registered fallback fails |

Use vLLM 0.30.0 and the registered `max_model_len` of **8,192** from the
[single-sample configuration](../config/task1_single_sample_v1.json). Bind
each model role to one smoke-verified hardware profile before benchmark
collection and keep that profile across development and evaluation. Use the
same fallback profile for both splits even when the small model runs on NRP.

The reported December 10, 2026 `kubectl` evidence for `trace-ai` shows
`nvidia.com/a100` quota equal to zero. Record that evidence in the allocation
input. Set `nrp_a100` and `nrp_a100_80gb` to false and `nrp_a100_quota` to
zero. The A100 route and Gemma-3-27B-it are unavailable for these runs.

## NRP smoke job

The [Job manifest](../../infra/nrp/amendment3-small-smoke-job.yaml) selects
`nvidia.com/gpu.product: NVIDIA-A10`, requests one GPU, and uses the
existing `uqroute-amendment3` PVC in `trace-ai`. Stage the approved
Amendment 3 checkout at `/workspace/uqroute-tc` and the verified exported
catalog at `/workspace/inputs/development-prompts.json` on that claim
before deploying. The Job writes the Hugging Face cache and model-specific
report, checksum, and server log to the same PVC. For Llama, use a distinct
Job name and set `SMOKE_MODEL` to `llama8b`. The Job reads `HF_TOKEN` from
the `uqroute-hf-token` Secret. The credential is optional for Qwen and
required for the gated Llama checkpoint.

Use the same PVC, checkout, runtime and output filename for interrupted
probes. The smoke runner reuses completed probes after checking the
checkpoint binding. Capture the runtime image digest with the deployment.
Resolve completed smoke reports using the same manifest tool with
`--amendment-3`. An A10 report is required before selecting the T4 backup
for a small model. Kaggle quota estimates include only the retained work
assigned to Kaggle.
