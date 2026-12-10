# BFCL recovery Amendment 3 · hardware profiles

This amendment is made before any benchmark collection under the amended
profiles. The preceding preregistration is tagged
[`prereg-amendment-2-final`](https://github.com/RavindraSSK/uqroute-tc/tree/prereg-amendment-2-final)
at commit `0897074`. This amendment supersedes the serving hardware and hardware contingencies in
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
Record fallback precision separately from the small-model profile.

| Profile | Effective profile-specific vLLM flags |
| --- | --- |
| NRP A10 | `--tensor-parallel-size 1`. The engine selects the attention backend and uses its default scheduling settings. |
| Kaggle T4 ×2 | `--tensor-parallel-size 2 --attention-backend TRITON_ATTN --enforce-eager --max-num-seqs 1 --max-num-batched-tokens 2048 --enable-chunked-prefill --distributed-executor-backend mp --disable-custom-all-reduce`. |

Both profiles use `--dtype float16 --max-model-len 8192
--gpu-memory-utilization 0.88`, explicit `--model`, `--revision`, and
`--tokenizer-revision` flags, and serve on `127.0.0.1` at the selected
port (8792 by default for smoke). Requests are sent one at a time.

The reported December 10, 2026 `kubectl` evidence for `trace-ai` shows
`nvidia.com/a100` quota equal to zero. Record that evidence in the allocation
input. Set `nrp_a100` and `nrp_a100_80gb` to false and `nrp_a100_quota` to
zero. The A100 route and Gemma-3-27B-it are unavailable for these runs.

## NRP staging and smoke jobs

The [PVC manifest](../../infra/nrp/amendment3-pvc.yaml) provisions 60 GiB
of ReadWriteOnce `rook-ceph-block` storage in `trace-ai`. The
[CPU staging pod](../../infra/nrp/amendment3-stage-pod.yaml) mounts the claim
at `/workspace`. Run these commands from a local checkout with the
approved `prereg-amendment-3` tag, the verified development catalog, and
access to `trace-ai`:

```bash
set -e
PREREG_COMMIT="$(git rev-parse --verify 'prereg-amendment-3^{commit}')" || exit 1
kubectl apply -f infra/nrp/amendment3-pvc.yaml
kubectl apply -f infra/nrp/amendment3-stage-pod.yaml
kubectl -n trace-ai wait --for=condition=Ready pod/uqroute-amendment3-stage --timeout=300s
kubectl -n trace-ai exec uqroute-amendment3-stage -- sh -euc '
  mkdir -p /workspace/inputs
  if [ ! -e /workspace/uqroute-tc ]; then
    git clone --depth 1 --branch prereg-amendment-3 \
      https://github.com/RavindraSSK/uqroute-tc.git /workspace/uqroute-tc
  fi
  actual="$(git -C /workspace/uqroute-tc rev-parse HEAD)"
  test "$actual" = "$1"
' stage "$PREREG_COMMIT"
kubectl -n trace-ai cp development-prompts.json \
  uqroute-amendment3-stage:/workspace/inputs/development-prompts.json
kubectl -n trace-ai delete pod uqroute-amendment3-stage --wait=true
```

After staging succeeds, use the [Qwen3-8B Job](../../infra/nrp/amendment3-small-smoke-job.yaml)
or the [Llama-3.1-8B Job](../../infra/nrp/amendment3-llama8b-smoke-job.yaml).
Run the Jobs sequentially on the same claim. The Job reads `HF_TOKEN` from
the `uqroute-hf-token` Secret. The credential is optional for Qwen and
required for the gated Llama checkpoint. Before the smoke starts, both Jobs
check the catalog against SHA-256
`72737945324ba36a79f905a59aae9ddbf706f2ca2317e9d4a170fbe882e30ca4`
and import the smoke module. Either failure exits the Job before any smoke
request. Each Job saves its package freeze under
`/workspace/outputs/amendment3/`, alongside the report, checksum, and server
log. The Hugging Face cache also lives on the PVC.

The Docker Hub Registry v2 manifest response for
`vllm/vllm-openai:v0.30.0` returned the multi-platform index digest
`sha256:8a69ffad015f138d7170c4ddc429e230a3bc1c1719f67e14324749df200a4b90`
in its `Docker-Content-Digest` header. The Linux amd64 manifest in that index
is `sha256:5f5e535216848d0c52159c8c13a0af04be5f6fe1a84e79914300610796f76d40`.
The Jobs pin the index digest. The CPU staging image is likewise pinned to
the Docker Hub index digest resolved for `alpine/git:2.49.1`.

Use the same PVC, checkout, runtime and output filename for interrupted
probes. The smoke runner reuses completed probes after checking the
checkpoint binding. Resolve completed smoke reports with `--amendment-3`
and the [example allocation input](amendment3-allocation.example.json),
after replacing the placeholder Kaggle quota with measured remaining time.
An A10 report is required before selecting the T4 backup for a small model.
Kaggle quota estimates include only the retained work assigned to Kaggle.
