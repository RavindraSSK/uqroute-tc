# Datasheet: UQRoute-TC saved model calls (v1)

Every model call made by the UQRoute-TC study of post-fault tool-call recovery, with the scored
episode outcomes. It lets anyone re-score, re-route or study the uncertainty signals of these runs
without a GPU. Counts below are generated into [`manifest.json`](manifest.json), which is the
authority if the two ever disagree.

## Motivation

- **Purpose.** To study when a small model's retry after a tool fault should be referred to a
  larger model: uncertainty signals (token NLL, surprisal), referral policies, and what a fallback
  can and cannot rescue. The paper's preregistered analyses all run from these files.
- **Gap filled.** Published tool-calling results rarely keep the raw calls, so routing and
  calibration claims cannot be re-checked or re-analysed. Here every request and response is kept,
  bound to the registered plan it ran under.

## Composition

- **Size.** 10,096 call records in 14 archives; 7,764 unique calls (registered reuse, such as
  Pair C's small-model calls seeded from Pair A, is stored in both archives).
- **Model pairs (small → fallback).**
  - Original study: Qwen2.5-7B-Instruct → Qwen2.5-14B-Instruct-AWQ (same 78 evaluation cases).
  - Pair A: Qwen3-8B → Qwen3-32B-AWQ.
  - Pair B: Llama-3.1-8B-Instruct → Gemma-3-27B-it (persistent faults).
  - Pair C: Qwen3-8B → Qwen2.5-72B-Instruct-AWQ.
  - N1: Pair A with the error text stripped from the fault message.
  - Amendment 9: Pair A with one more fault, `interface_change`, that a re-send cannot pass.
  - Amendment 10: Pair A with `interface_change_unstated`, the same fault with an opaque new
    name and an error that does not say which argument changed.
  - Amendment 11: Pair A's small-model calls (copied) with a fallback that re-plans the step
    from the first-call messages only; one `transient/replan/<case>/fresh/original` call per
    case.
- **Tasks.**
  - BFCL multi-turn base: all 98 eligible cases, 20 for development and 78 for evaluation.
  - Four recoverable faults are injected after the first tool call: schema drift, rate limit,
    timeout and adversarial error. Authorization denial is a terminal control. Amendment 9 adds
    `interface_change` (an argument renamed in the backend; every call with the old name fails);
    Amendment 10 adds `interface_change_unstated` (the new name is opaque and the error gives only
    the updated schema).
  - ToolMisuseBench: the frozen task panel of Pairs A and C.
- **One record (one call).**
  - Identity: the call key (setting, role, case, fault, arm, variant), the model and the SHA-256 of
    the messages.
  - Content: the full chat messages and the raw response, with top-5 token log probabilities.
  - Derived: the parsed tool call (or none if unparsable), the mean token NLL, token evidence
    (visible spans, max surprisal), latency and token usage.
- **Roles.**
  - `initial`: the first call.
  - `small`: the small model's post-fault retry.
  - `fallback`: the large model's answer to the same post-fault state.
  - `continuation`: later turns.
  - `retry`: ToolMisuseBench's small retry.
- **Episode outcomes.** For every case × fault × arm, `bfcl-rows.json` (or `*-rows.json` in
  development) holds the policies' actions and success on the registered primary endpoint, plus
  the gate's route. `bfcl-summary.json` holds the registered fault-macro rates and intervals.
- **Integrity.** Each record has its own `.sha256` sidecar inside the archive, and each archive and
  scored file has a committed sidecar. The loader verifies them on every read. The original
  study's archive predates per-record sidecars: it is verified as a whole, against its committed
  sidecar and the SHA-256 that its scored summary recorded, and holds its own rows and summary.
- **Personal or sensitive data.** None. Tools are simulated (file systems, trading, travel and
  similar BFCL/ToolMisuseBench environments) and no human participants were involved. Some
  adversarial-error faults contain deliberately misleading error text: that is the experimental
  condition.

## Collection process

- **When and where.** December 2026, one NVIDIA A100 80GB per role on a cloud GPU service, vLLM
  0.30.0 from a pinned image digest, context 8192, tensor parallel 1.
- **Sampling.** Temperature 0.01, top-p 0.8, top-k 20, repetition penalty 1.05, seed 42, at most
  256 new tokens. The system prompt asks for exactly one JSON object with `name` and `parameters`.
- **Order and preregistration.** Every run of Pairs A, B, C and N1 follows a plan whose git tag
  predates its data (see `registration_tag` per archive in the manifest). The original study ran
  at the project revision recorded in its manifest, before git tags were used. Development runs came first. Cutoffs were frozen
  and tagged before any evaluation call. Evaluation results were not viewed before their plan was
  tagged.
- **Model revisions.** Pinned Hugging Face revisions. Each run's `manifest.json` (listed under
  `scored_files`) records them with the image digest.

## Preprocessing

None of the stored calls are filtered or edited. Parsing (`action`) and NLL are computed by the
study's strict parser and token-evidence code at collection time and stored with the raw response,
so they can be recomputed from `response_text` and `logprobs`.

## Uses

- **Intended.**
  - Re-checking the paper's numbers (`python -m tools.reproduce`).
  - New referral or abstention policies scored offline against the saved small and fallback
    answers.
  - Calibration and uncertainty studies of tool calls after faults.
  - Error analysis of what large models fix.
- **Limits.**
  - 78 evaluation cases (77 case groups): intervals are wide.
  - One benchmark family carries the main BFCL results.
  - Outcomes are the registered primary endpoint (the next tool call), not full-conversation
    success, which is also recorded.
- **Not intended.** Ranking models in general (one prompt format, near-greedy decoding, short
  budgets). Training on a model's outputs without checking that model's terms (below).

## Distribution and licenses

- **Distribution.** In the repository under `docs/evidence/`, and as a deterministic bundle
  `uqroute-tc-calls-v1.tar.gz` built by `python -m tools.release.build --bundle dist`. The bundle
  holds the archives, their scored files, a JSON Lines export, this datasheet, the manifest and the
  loader.
- **Prompts.**
  - BFCL data: Apache-2.0.
  - ToolMisuseBench tasks: CC BY 4.0. Cite the benchmark when redistributing.
- **Model outputs.** Subject to each model's terms:
  - Qwen3-8B and Qwen3-32B-AWQ: Apache-2.0.
  - Qwen2.5-72B-Instruct-AWQ: Qwen License.
  - Llama-3.1-8B-Instruct: Llama 3.1 Community License.
  - Gemma-3-27B-it: Gemma Terms of Use.
- **Code.** The repository's license.

## Maintenance

The release is versioned (`v1`) and frozen: records are never edited, and corrections, if any,
appear as a new version with its own manifest. Questions and errata go through the repository's
issue tracker.

## Reading it

```python
from tools.release.calls import ARCHIVES, records

for call in records(ARCHIVES["pairA-eval"]["path"]):
    if call["role"] == "small" and call["fault"] == "adversarial_error":
        print(call["case_id"], call["nll"], call["action"])
```

`python -m tools.release.calls export --out dist/calls` writes one JSON Lines file per archive
(add `--keep-logprobs` for token log probabilities).
