# BFCL recovery Amendment 5 · Gemma message role merging

This amendment is made **before any development or held-out benchmark
collection for the registered new model pairs**. Only smoke testing has
run so far. The preceding registration is
[Amendment 4](BFCL_RECOVERY_AMENDMENT_4_MODAL_A100.md), tagged
`prereg-amendment-4` at `5047037`. The smoke runner on `main` was
`b6c0df2`.

## Smoke evidence and change

On Modal A100-80GB, Qwen3-8B, Qwen3-32B-AWQ, and Llama-3.1-8B passed the
synthetic, BFCL, and ToolMisuseBench probes. Gemma-3-27B failed at
`bfcl_tokenization` with HTTP 400. The vLLM log reported “Chat template
rejected the request: Conversation roles must alternate
user/assistant/user/assistant/...”. The subsequent `EngineDeadError` came
from server shutdown.

The registered development catalog contains 48 of 484 BFCL rows and 0 of
108 ToolMisuseBench rows with non-alternating roles after the leading
system message. The
[BFCL continuation builder](../../tools/bfcl_recovery_v1/experiment.py#L291)
can put a user message containing a tool result immediately before the next
user turn. Recovery histories can be constructed with the same role
sequence during collection.

For Gemma-3-27B and its registered backup Gemma-3-12B only, merge
consecutive messages with the same role into one message at request time.
Join content strings with two newline characters (`\n\n`) in their
original order. Keep a leading system message as is. Preserve all content
without dropping, reordering, or rewriting it. Use the same formatting for
tokenization and chat completion, in smoke, development, and held-out
collection. Qwen and Llama request payloads remain byte-identical.

The gate score is mean token negative log likelihood (NLL) from the small
model's retry, which is Llama's for Pair B. The formatting change applies
only to Gemma's fallback input and is identical across all arms and
conditions. Record `prompt_sha256` and `merged_prompt_sha256` for Gemma
in smoke probes and collection records. Hash the original and formatted
message lists with the same canonical JSON serialization.

The recorded template HTTP 400 is a harness compatibility failure and
does not qualify for switching to Gemma-3-12B. Preserve its report,
checksum, and log, then rerun Gemma-3-27B through the amended formatter.
Use Gemma-3-12B only after a recorded primary smoke failure that qualifies
under the registered fallback rule.

## Unchanged measurement settings

| Setting | Registered value |
| --- | --- |
| Hardware and serving | Modal A100-80GB, 8 CPU cores, 64 GiB host RAM, tensor parallel size 1, GPU memory utilization 0.88, engine-default attention and scheduling, one request at a time, and the same image digest |
| Engine and context | vLLM 0.30.0, `max_model_len=8192` |
| Sampling | `temperature=0.01`, `top_p=0.8`, `top_k=20`, `repetition_penalty=1.05`, `seed=42`, `max_tokens=256`, top-5 logprobs, Qwen thinking disabled |
| Development catalog SHA-256 | `72737945324ba36a79f905a59aae9ddbf706f2ca2317e9d4a170fbe882e30ca4` |
| Model pairs and revisions | Pair A uses Qwen3-8B FP16 and Qwen3-32B-AWQ FP16 with Qwen3-14B-AWQ FP16 as backup. Pair B uses Llama-3.1-8B-Instruct FP16 and Gemma-3-27B-it BF16 with Gemma-3-12B-it FP16 as backup. Checkpoint and tokenizer revisions are unchanged. |
| Arms | Primary `A.BFCL.original`. Secondary `A.BFCL.structured`, `A.ToolMisuseBench.original`, and `B.BFCL.original`. |
| Cutoff | Fit on development data only. Refer the top 25% of usable, scored development retries under the registered rule, then freeze before evaluation. |
| Control and intervals | Matched-random control, 2,000 paired group-bootstrap draws, registered seed |
| Quota-only arm drop order | Keep `A.BFCL.original`. Drop `A.BFCL.structured`, then `A.ToolMisuseBench.original`, then `B.BFCL.original` only as required by remaining Modal quota. |

The frozen splits, faults, endpoint definitions, probe selection rule,
Gemma-3-12B validity checks, metrics, and reporting rules are unchanged.
Smoke uses the synthetic schema and the longest rendered prompts from the
two frozen development panels. No held-out prompts are used during smoke.

## Addendum: Gemma end-of-turn token

In the Modal A100-80GB smoke rerun after role merging, before any
development or held-out collection, BFCL tokenization succeeded and all
three Gemma-3-27B probes returned completions. All three failed chosen-token
UTF-8 alignment. The synthetic and ToolMisuseBench outputs parsed, the
BFCL output did not, and all three had finite log-probabilities. The
synthetic probe in the first attempt had the same alignment failure.

The validator now recognizes Gemma's terminal `<end_of_turn>` and `<eos>`
tokens. It can exclude only one final recognized token and only when
the full bytes differ and removing that token yields an exact match with
the visible UTF-8 output. It records the exclusion in
`excluded_trailing_token` as before. This is a validator-only change.
The routing gate still uses the small model's (Qwen or Llama) retry
scores, whose behavior is unchanged.
