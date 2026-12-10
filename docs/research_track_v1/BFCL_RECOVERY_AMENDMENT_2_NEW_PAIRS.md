# BFCL recovery Amendment 2 · replication with newer model pairs

## Question and scope

Does development-frozen mean-token-NLL routing improve executable faulted-turn recovery over matched-random referral for a newer model pair?

| Registration | Pair | Benchmark and prompt arm |
| --- | --- | --- |
| Primary | A | BFCL original |
| Secondary | A | BFCL structured |
| Secondary | A | ToolMisuseBench v0.2 original |
| Secondary | B | BFCL original |

This table fixes the pairs and arms before any development run. Freeze the selected serving profiles and record any dropped run before benchmark collection. Drop an arm or pair only for documented compute or execution-access failure, such as quota, GPU availability, or denied checkpoint access. Never drop or switch an arm based on recovery outcomes, effect estimates, or intervals. Preserve the original development feasibility rules and report any protocol stop as such. Report every registered arm, including omissions and incomplete runs.

Reuse the [BFCL panel](../../config/bfcl_multiturn_panel_v1.json) and the [original preregistration](BFCL_MULTITURN_RECOVERY_PREREGISTRATION.md), including Amendment 1a. Its 20 development cases and 78 evaluation cases are disjoint. This is a model-pair replication on the same panel. Additional model outputs from the same tasks do not increase the number of independent evaluation groups. The published comparison with the prior Qwen pair is descriptive, especially if the sets of exposed episodes differ.

## Model and serving bindings

Use the same revision for model weights and tokenizer in each row.

| Pair | Role and serving profile | Model | Hugging Face revision |
| --- | --- | --- | --- |
| A | Initial call, retry, continuation · Kaggle T4 ×2 | [Qwen3-8B](https://huggingface.co/Qwen/Qwen3-8B/tree/b968826d9c46dd6066d109eabc6255188de91218) | `b968826d9c46dd6066d109eabc6255188de91218` |
| A | First fallback choice · Kaggle T4 ×2 or NRP A100 | [Qwen3-32B-AWQ](https://huggingface.co/Qwen/Qwen3-32B-AWQ/tree/0499c3ac83fdef8810b907a23894ba91e95eddd8) | `0499c3ac83fdef8810b907a23894ba91e95eddd8` |
| A | Contingency fallback · Kaggle T4 ×2 | [Qwen3-14B-AWQ](https://huggingface.co/Qwen/Qwen3-14B-AWQ/tree/31c69efc29464b6bb0aee1398b5a7b50a99340c3) | `31c69efc29464b6bb0aee1398b5a7b50a99340c3` |
| B | Initial call, retry, continuation · Kaggle T4 ×2 | [Llama-3.1-8B-Instruct](https://huggingface.co/meta-llama/Llama-3.1-8B-Instruct/tree/0e9e39f249a16976918f6564b8830bc894c89659) | `0e9e39f249a16976918f6564b8830bc894c89659` |
| B | First fallback choice · NRP A100 | [Gemma-3-27B-it](https://huggingface.co/google/gemma-3-27b-it/tree/005ad3404e59d6023443cb575daa05336842228a) | `005ad3404e59d6023443cb575daa05336842228a` |
| B | Contingency fallback · Kaggle T4 ×2 | [Gemma-3-12B-it](https://huggingface.co/google/gemma-3-12b-it/tree/96b6f1eccf38110c56df3a15bffe176da04bfd80) | `96b6f1eccf38110c56df3a15bffe176da04bfd80` |

Use sequential vLLM 0.30.0 serving. Use FP16 for all models on Kaggle T4 ×2 and for all Qwen checkpoints, including Qwen fallback on NRP. Serve Gemma-3-27B-it in bfloat16 (BF16) on a single 80 GB NRP A100 to avoid FP16 numerical instability. Use tensor parallel size 2 on Kaggle T4 ×2 and size 1 on a single NRP A100. Use native AWQ for the Qwen fallback checkpoints and unquantized weights for Gemma.

1. **Pair A.** Smoke-test Qwen3-32B-AWQ on Kaggle T4 ×2. If it fails to load, runs out of memory at the maximum real development context, lacks usable log probabilities, or projects beyond the remaining Kaggle quota, use the same revision on an NRP A100 in namespace `trace-ai` and smoke-test it there. If an eligible A100 allocation is unavailable, smoke-test and use Qwen3-14B-AWQ on Kaggle T4 ×2. If the selected contingency fails, record the failure and stop affected arms before collection.
2. **Pair B.** Use Gemma-3-27B-it in BF16 on an 80 GB NRP A100 in namespace `trace-ai`. A 40 GB-only allocation counts as A100 unavailable for Pair B. If an 80 GB A100 is unavailable, smoke-test and use Gemma-3-12B-it in FP16 on Kaggle T4 ×2. If the selected fallback fails preflight or smoke, record the failure and stop affected arms before collection.

Pin the chosen models and serving profiles before the first benchmark collection request. Record the smoke results, remaining quota, availability or failure evidence, and contingency decision in the preflight manifest. When the fallback runs on NRP, record its hardware and precision separately as allowed by the original preregistration. The gate scores come solely from the small model on Kaggle T4 ×2, so fallback precision does not enter the score calculation. Keep each role on its selected hardware, precision, and serving profile across development and evaluation, with separate checkpoint bindings. Record the exact GPU, driver, container or package lock, model and tokenizer revisions, request settings, and code hashes.

## Preflight and smoke tests

- Verify the pinned BFCL wheel and trajectories on CPU. Before requesting GPU time, verify authenticated download access to the pinned Llama and Gemma revisions needed by Pair B, including the tokenizer and a gated weight shard or its download authorization. Use `HF_TOKEN` from the environment. Record access status and the revision only.
- For every model and hardware profile attempted, smoke-test a synthetic tool schema, then the single longest BFCL development prompt and the single longest ToolMisuseBench development prompt. Determine length by the model's pinned chat template and tokenizer, using prompt inputs only and a deterministic case-ID tie break. Use the frozen development panels. Reserve 256 generated tokens on each request and record actual output length if generation ends early. These requests measure serving feasibility and are excluded from cutoff fitting and benchmark outcomes.
- Record model load, rendered prompt length, peak GPU memory per device, generated tokens per second, wall time, log-probability availability and token-to-output alignment, effective request settings, and the synthetic one-object response check. Estimate required Kaggle accelerator time from measured throughput, request counts and startup overhead for the registered runs, and compare it with the quota remaining at preflight. Treat missing log probabilities or failed token alignment as a smoke failure. For the Gemma-3-12B-it FP16 contingency, both longest real development prompts must also yield a non-empty response that parses under the one-object contract and contains no NaN log probabilities. Record failure of any check as a smoke failure before collection. Do not collect benchmark data until the selected profiles pass.

Pass `chat_template_kwargs.enable_thinking=false` for every Qwen3 request. Reuse the BFCL prompt-based JSON contract, parser and aligned NLL scorer. Use temperature 0.01, top-p 0.8, top-k 20, repetition penalty 1.05, request seed 42, 256 generated tokens and five top log-probabilities. Record the effective settings. Calibrate each small model independently because tokenization and score distributions can differ. A runtime or request-profile change after the first benchmark collection request requires a recorded amendment and a fresh development freeze for that profile.

## Quota-only arm drop order

Before any smoke run, register this order for aggregate Kaggle quota shortfalls.
Resolve the registered serving contingencies first.
A profile whose smoke report fails only at the quota stage, with all probes passing,
counts as usable for this drop-order step, except Qwen3-32B-AWQ on Kaggle T4 ×2, whose
quota failure triggers the registered NRP A100 contingency.
If the manifest's aggregate
Kaggle projection exceeds the remaining quota, drop the first eligible arm in
this order, recompute the projection for the remaining arms, and repeat only
while the projection exceeds quota.

1. `A.BFCL.structured`
2. `A.ToolMisuseBench.original`
3. `B.BFCL.original`

Always retain `A.BFCL.original`. If the primary arm alone exceeds quota, the
manifest remains unready for collection. Count shared initial BFCL requests
once per small-model profile for the retained BFCL arms, and recompute startup
overhead for the retained workload. Record the dropped arm, the quota-only
reason, and the projections before and after each drop. Recovery outcomes
play no role in this decision.

## Development and evaluation

- Run only frozen development cases first. Preserve the original recoverable faults, authorization stop, exposure accounting and development-only transient-to-persistent selection rule. Apply saturation and feasibility checks to the registered arms only. Report terminal stops, unexposed cases, transport failures and persistent reachability separately.
- For each registered arm, set the optional referral cutoff to the observed development score that permits at most floor(0.25 × usable scored retries) referrals, referring strictly higher scores and keeping ties. An unusable or unscored retry triggers a mandatory referral. Fit the hybrid cutoff separately from development histories reaching its gate. Apply the original feasibility rules if a cutoff cannot be frozen.
- CPU-replay the development evidence. Commit the resulting cutoffs, selected fault setting, provenance and archive SHA-256 to the task branch before the evaluation runner reads evaluation cases. Bind the evaluation manifest to that committed freeze and reject mismatched checkpoints.
- For each pair, regenerate the shared small-model initial call, retry, fallback, hybrid candidates and continuation as applicable. Pair B generates new fallback responses because its initial call and recovery context can differ. Each compared policy starts from the same initial execution and post-fault snapshot within a pair and prompt arm. Keep pairs and splits in separate checkpoint directories. Persist completed requests atomically, publish resumable checkpoint archives at regular batch boundaries and on handled exits, and skip saved requests only after verifying the run manifest and request binding. Keep any credentials in environment variables and exclude them from logs, manifests, and archives.

## Outcomes and evidence

Use the original primary endpoint, including reference result and simulator-state checks, and the secondary full-conversation endpoint. The primary estimand is the fault-macro percentage-point difference between the gate and expected matched random over exposed recoverable episodes. Match mandatory referrals and optional fallback counts within each recoverable fault. An interval wholly above zero supports the directional primary claim. Use 2,000 paired percentile bootstrap draws with seed 42, resampling whole connected groups with shared draws across faults.

Report small-only, always-fallback, gate, matched random, deterministic repair, live hybrid and saved-model oracle. Include per-fault outcomes, fallback and total model calls, and tool attempts. Identify the hybrid's extra attempt and the oracle's access to both outcomes. Keep the authorization controls outside the recovery denominator. Commit new evidence JSON and archive hashes separately from the published evidence, with a CPU replay that reconstructs outcomes and intervals from saved calls.

## ToolMisuseBench replication

Run Pair A on the original prompt of the existing [pinned ToolMisuseBench v0.2 study](TOOLMISUSEBENCH_STRUCTURED_FEEDBACK_V1.md), using its existing 60 development and 120 evaluation tasks and official executable success check. The split and template groups are reused. This is a model-pair replication because the [unused-template audit](TOOLMISUSEBENCH_V2_FEASIBILITY.md) ruled out a fresh balanced panel on that release. Freeze a separate development cutoff using the same 25% rule, preserve the authorization stop and exact matched-random budget, and use the original domain-stratified wording-template bootstrap with 2,000 draws and seed 42. Report the original study's all-task endpoint and a recoverable, observed-fault breakdown separately.
