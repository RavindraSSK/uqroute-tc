# BFCL recovery Amendment 2 · replication with newer model pairs

## Question and scope

Does development-frozen mean-token-NLL routing improve executable faulted-turn recovery over matched-random referral for a newer model pair? The primary comparison is Pair A on BFCL with the original prompt. The structured arm and Pair B are secondary and may be omitted if compute is unavailable. Record which arms and pairs will run before generating their evaluation outputs. Report every attempted arm, including stopped or incomplete runs.

Reuse the [BFCL panel](../../config/bfcl_multiturn_panel_v1.json) and the [original preregistration](BFCL_MULTITURN_RECOVERY_PREREGISTRATION.md), including Amendment 1a. Its 20 development cases and 78 evaluation cases are disjoint. This is a model-pair replication on the same panel. Additional model outputs from the same tasks do not increase the number of independent evaluation groups. The published comparison with the prior Qwen pair is descriptive, especially if the sets of exposed episodes differ.

## Model and serving bindings

Use the same revision for model weights and tokenizer in each row.

| Pair | Role | Model | Hugging Face revision |
| --- | --- | --- | --- |
| A | Initial call, retry, continuation | [Qwen3-8B](https://huggingface.co/Qwen/Qwen3-8B/tree/b968826d9c46dd6066d109eabc6255188de91218) | `b968826d9c46dd6066d109eabc6255188de91218` |
| A and B | Fallback | [Qwen3-32B-AWQ](https://huggingface.co/Qwen/Qwen3-32B-AWQ/tree/0499c3ac83fdef8810b907a23894ba91e95eddd8) | `0499c3ac83fdef8810b907a23894ba91e95eddd8` |
| B | Initial call, retry, continuation | [Llama-3.1-8B-Instruct](https://huggingface.co/meta-llama/Llama-3.1-8B-Instruct/tree/0e9e39f249a16976918f6564b8830bc894c89659) | `0e9e39f249a16976918f6564b8830bc894c89659` |

Use Kaggle GPU T4 ×2 with sequential vLLM 0.30.0 serving, FP16 dtype and tensor parallel size 2 for every model, including the fallback. Use the checkpoint's native AWQ quantization for fallback. Use the same serving profile for development and evaluation for each model. Pin the container or package lock, exact GPU, driver, model and tokenizer revisions, request settings and code hashes in the run manifest. The CPU preflight verifies the pinned BFCL wheel and trajectories. A GPU smoke test uses a synthetic schema and verifies model load, the one-object response contract, visible response log-probabilities, token alignment, and the effective request settings before benchmark collection. If either model fails the T4 ×2 smoke test, stop and record the failure before any benchmark request.

Pass `chat_template_kwargs.enable_thinking=false` for every Qwen3 request. Reuse the BFCL prompt-based JSON contract, parser and aligned NLL scorer. Use temperature 0.01, top-p 0.8, top-k 20, repetition penalty 1.05, request seed 42, 256 generated tokens and five top log-probabilities. Record the effective settings. Calibrate each small model independently because tokenization and score distributions can differ. A runtime or request-profile change after the first benchmark request requires a recorded amendment and a fresh development freeze for that profile.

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
