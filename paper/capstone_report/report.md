---
bibliography: ../references.bib
---

# UQRoute-TC — Uncertainty-Gated Routing and Recovery for Reliable Tool Calling

Ravindra Siva Sai Kumar Medicharla · M.S. in Artificial Intelligence · Saint Louis University

## Abstract

Tool-using language models must decide how to recover after a tool call fails.
Escalating every failure to a larger model increases model use. Selective
escalation is useful only if the gate identifies cases where the larger model
helps. UQRoute-TC tests uncertainty gating at the post-fault recovery moment
against matched-random escalation on three benchmarks, two with executable
completion. The gate scores a small-model retry using mean token negative
log-likelihood and applies a development-frozen cutoff. On RobustBench-TC,
ToolMisuseBench, and the original BFCL prompt, the gate gained 2.91, 2.36,
and 2.75 percentage points over matched random, respectively, with paired
95% confidence intervals above zero. The structured BFCL interval included
zero. The gate made fewer fallback calls than always-fallback on all three
reported panels. The success interval was above zero on RobustBench-TC,
included zero on BFCL, and was unavailable on ToolMisuseBench. Deterministic
repair remained competitive, and the BFCL hybrid improved completion with
an additional attempt opportunity. Static gates showed no clear advantage
over matched random. These results support post-fault case selection under
a fixed fallback budget while identifying where simpler recovery remains competitive.
[RobustBench-TC evidence][rb] · [ToolMisuseBench evidence][tmb] · [BFCL evidence][bfcl]

## 1 Introduction

Tool-calling agents use language-model outputs to choose functions and fill
their arguments. A plausible call can still fail when an API changes its
schema, times out, or returns an error the agent must interpret. After that
failure the agent has both the attempted call and the fault response. This
creates a decision distinct from choosing a model for the initial request.
The system can ask a smaller model for a retry and decide whether that
particular proposal warrants escalation.

The contribution is **uncertainty gating at the post-fault recovery moment in
tool calling, tested against matched-random escalation on three benchmarks,
two with executable completion**. Matched random preserves the gate's budget
and mandatory referrals. Comparing at a fixed budget tests whether
uncertainty helps select which cases should receive the larger model.
The experiments use frozen models and development-selected operating points.
[RobustBench-TC protocol][protocol] · [ToolMisuseBench design][tmb] · [BFCL preregistration][bfcl-prereg]

The held-out findings were:

- The Qwen recovery gate on RobustBench-TC and the original-prompt gates
  on ToolMisuseBench and BFCL beat matched random with paired intervals
  above zero. The structured BFCL interval included zero.
  [RobustBench-TC][rb] · [ToolMisuseBench][tmb] · [BFCL][bfcl]
- The gate used fewer fallback calls than always-fallback on each reported
  panel. A paired interval above zero supported the success contrast on
  RobustBench-TC. [RobustBench-TC][rb] · [ToolMisuseBench][tmb] · [BFCL][bfcl]
- Deterministic repair tied the ToolMisuseBench gate and was close to the
  BFCL gate. The BFCL repair-first hybrid improved faulted-turn completion
  over the gate with a larger attempt budget. [ToolMisuseBench][tmb] · [BFCL][bfcl]
- Structured feedback reduced small-model retry success on both executable
  benchmarks. The static gates offered no clear gain over matched random.
  [ToolMisuseBench][tmb] · [BFCL][bfcl] · [RobustBench-TC][rb]

## 2 Background and related work

Ramírez, Birch, and Titov use uncertainty in a small model's generation
for two-tier selection without training an auxiliary router
[@ramirez2024twotier]. ReDAct applies calibrated deferral to decisions in
sequential embodied-agent environments [@piatrashyn2026redact]. UQRoute-TC
applies uncertainty deferral to the retry after an observed tool fault.
Holding fallback volume fixed tests whether selecting the right episodes
matters beyond that volume.

UCCI maps token-level uncertainty to an estimated error probability with
isotonic regression and chooses an escalation threshold through constrained
cost optimization [@kotte2026ucci]. Here the isotonic analysis diagnoses
operating points on saved outputs and the main comparisons use the frozen
NLL rule. Mapes et al. study embedding-based tool-call routers under
distribution shift on BFCL and use simple call validity checks as a runtime
verification signal [@mapes2026lightweightrouters]. UQRoute-TC uses usability
checks for mandatory referrals and ranks usable retries by uncertainty for
optional referrals. [Calibration evidence][calibration] · [BFCL preregistration][bfcl-prereg]

ToolRobustBench investigates stage-specific perturbations and failure
diagnosis [@zheng2026toolrobustbench]. The BFCL evaluates function calling
through agentic and multi-turn tasks [@patil2025bfcl]. ToolMisuseBench
provides a deterministic fault-injection sandbox, executable completion
checks, and a repair baseline [@baral2026toolmisusebench]. UQRoute-TC uses
that sandbox to compare model recovery at matched budgets and benchmark it
against repair. Kaynar, Yan, and Kingsford study silent failures, including
degraded outputs an agent treats as valid, and evaluate verification-first
oversight [@kaynar2026fabricate]. Their design measures fault detection and
grounding. UQRoute-TC measures the choice of recovery model once a fault
has been exposed.

The citation keys resolve against the [project bibliography](../references.bib).

## 3 Method

### 3.1 Post-fault uncertainty gate

Paired policies share an initial call and fault context. The smaller model
proposes a retry. Its uncertainty is whole-output mean token negative
log-likelihood, $u=-\frac{1}{T}\sum_{t=1}^{T}\log p(y_t\mid y_{<t},x)$,
where $x$ is the recovery input and $y$ is the generated retry. A higher
score indicates lower average model probability for the emitted tokens.
The gate refers a usable, scorable retry to the fallback when its score
exceeds the development-frozen cutoff. Ties retain the small retry. An
unusable call or unavailable score triggers mandatory referral in an
eligible recovery episode. Optional referrals are the extra cases selected
by score. Terminal authorization denials in the executable benchmarks
end the episode. [RobustBench-TC protocol][protocol] · [ToolMisuseBench cutoffs][tmb] ·
[BFCL gate implementation](../../tools/bfcl_recovery_v1/experiment.py)

RobustBench-TC uses model-specific recovery thresholds. The executable
studies freeze separate cutoffs for the original and structured prompts.
The structured prompt adds the attempted call and a schema diagnostic to
the fault context. BFCL freezes separate hybrid cutoffs on the development
histories where the model can follow a failed repair.
[RobustBench-TC protocol][protocol] · [ToolMisuseBench evidence][tmb] · [BFCL development cutoffs][bfcl-dev]

### 3.2 Matched random and always-fallback

Matched random preserves mandatory referrals and allocates the same number
of optional calls without using NLL. RobustBench-TC averages assignments
from fixed seeds within each model and endpoint. ToolMisuseBench matches
within domain and fault strata. BFCL matches within prompt arm and fault
strata. The latter two use expected outcomes under matched assignments.
Always-fallback uses the larger candidate for every eligible recovery
episode. Request accounting includes a small retry whenever required by
the policy. [RobustBench-TC comparator](../../tools/held_out_evaluation_v1/summarize_results.py) ·
[ToolMisuseBench design][tmb-design] · [BFCL comparator](../../tools/bfcl_recovery_v1/experiment.py)

### 3.3 Deterministic repair and live hybrid

Deterministic repair uses fault metadata and known schema operations. It
can reissue an unchanged call for a recoverable transient error or repair
a schema discrepancy by removing an unknown argument, renaming an alias,
or casting a value. It makes no recovery model request. The BFCL live
hybrid attempts eligible repair in the simulator. After a recoverable
repair failure it constructs a new context from the resulting state and
applies its frozen gate. This branch can execute an additional tool attempt.
[ToolMisuseBench repair][tmb-design] · [BFCL preregistration][bfcl-prereg]

## 4 Experimental setup

### 4.1 Benchmarks and endpoints

| Benchmark | Endpoint | Development and held-out grouping |
| --- | --- | --- |
| RobustBench-TC | Agreement with the clean-anchor tool-call reference after injection. ToolEyes tool-name relevance is separate. | 140 primary development groups and 59 primary held-out canonical groups. The static confirmatory analysis uses perturbed cases. [Frozen split](../../docs/splits/group_split_v1.json) · [Held-out evidence][rb] |
| ToolMisuseBench | Executable sandbox task completion. The structured-prompt retry contrast uses all evaluation tasks. | 60 development tasks across 8 wording templates and 120 evaluation tasks across 15 disjoint templates. Of the evaluation tasks, 96 were retry-eligible. [Panel and evidence][tmb] |
| BFCL multi-turn Base | Primary success executes the faulted turn and matches the reference result and simulator state. Full-conversation success is secondary. | 20 development cases in 20 connected groups and 78 held-out cases in 77 groups. Each arm has 304 exposed recoverable episodes. The two unparsed initial calls per fault did not expose a fault. Authorization controls are separate. [Frozen panel][bfcl-panel] · [Evaluation evidence][bfcl] |

### 4.2 Models and serving

The cross-benchmark recovery comparison uses Qwen 7B and Qwen 14B AWQ.
RobustBench-TC also evaluates the smaller Qwen and Llama models. Model and
tokenizer revisions were pinned together.

| Role | Checkpoint | Model and tokenizer revision |
| --- | --- | --- |
| Small model, RobustBench-TC | Qwen2.5-1.5B-Instruct | 989aa7980e4cf806f80c7fef2b1adb7bc71aa306 |
| Small model, RobustBench-TC | Llama-3.2-3B-Instruct | 0cb88a4f764b7a12671c53f0838cd831a0843b95 |
| Small model, cross-benchmark headline | Qwen2.5-7B-Instruct | a09a35458c702b33eeacc393d103063234e8bc28 |
| Fallback | Qwen2.5-14B-Instruct-AWQ | 539535859b135b0244c91f3e59816150c8056698 |

[Model configuration](../../docs/config/task1_single_sample_v1.json) · [ToolMisuseBench model profiles][tmb] · [BFCL model profiles][bfcl-panel]

ToolMisuseBench and BFCL used Kaggle T4 ×2 with FP16 and vLLM 0.30.0.
RobustBench-TC's Kaggle FP16 recovery amendment used two T4s for Qwen 7B
and one T4 each for Qwen 1.5B and Llama 3B. The fallback used T4.
RobustBench-TC static fallback evidence spans Colab and Kaggle. The
serving logs record an effective temperature of 0.01.
[RobustBench-TC results][rb-report] · [Runtime amendment][rb-runtime] ·
[ToolMisuseBench runtime][tmb] · [BFCL runtime][bfcl-panel]

### 4.3 Frozen design and intervals

RobustBench-TC used the approved held-out protocol for scoring, thresholds,
and group separation. The Kaggle recovery hardware amendment was approved
after static outcomes had been viewed and before held-out post-fault
outputs were available. ToolMisuseBench froze the template partitions
and arm cutoffs before evaluation. BFCL pre-registered endpoints, policies,
and a saturation rule. Amendment 1 revised the overlap exclusion rule and
froze the split before collection. Amendment 1a clarified independence.
Amendment 1b records the serving profile and implementation. Development
selected the transient setting. The held-out evaluation used it with the
frozen cutoffs.
[RobustBench-TC protocol][protocol] · [Runtime amendment][rb-runtime] ·
[ToolMisuseBench design][tmb-design] · [BFCL preregistration][bfcl-prereg] · [BFCL development evidence][bfcl-dev]

| Benchmark | Resampling unit | Draws | Seed | Overall aggregation |
| --- | --- | ---: | ---: | --- |
| RobustBench-TC | Canonical base group, stratified by source benchmark | 2,000 | 1729 | Case-weighted within endpoint. [Evidence][rb] |
| ToolMisuseBench | Wording template, stratified by domain | 2,000 | 42 | Evaluation-task completion. [Evidence][tmb] |
| BFCL | Connected case group, with paired draws shared across faults | 2,000 | 42 | Equal weight across exposed recoverable fault strata. [Panel][bfcl-panel] · [Evidence][bfcl] |

Reported 95% intervals are pointwise paired percentile intervals. The
studies use distinct endpoints and group designs, so each contrast is
reported separately.

## 5 Results

### 5.1 Gate versus matched random

| Benchmark and arm | Difference (pp) | 95% CI (pp) | Evidence |
| --- | ---: | ---: | --- |
| RobustBench-TC, Qwen 7B recovery | +2.91 | [+1.08, +5.04] | [Held-out metrics][rb] |
| ToolMisuseBench, original prompt | +2.36 | [+0.56, +4.74] | [Structured-feedback metrics][tmb] |
| BFCL, original prompt | +2.75 | [+0.51, +5.27] | [Held-out metrics][bfcl] |
| BFCL, structured prompt | +2.86 | [−0.02, +5.80] | [Held-out metrics][bfcl] |

![Four paired gate-minus-matched-random estimates and intervals](figures/gate_vs_matched_random.png)

**Figure 1.** Gate-minus-matched-random success in percentage points.
The dashed line marks zero. The structured BFCL interval extends slightly
below it. [Vector figure](figures/gate_vs_matched_random.pdf)

### 5.2 Gate versus always-fallback

| Benchmark and arm | Gate successes | Always-fallback successes | Gate fallback calls | Always-fallback calls | Difference (pp) [95% CI] | Evidence |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| RobustBench-TC, Qwen 7B recovery | 93 | 85 | 203 | 258 | +3.10 [+0.78, +5.43] | [Held-out metrics][rb] |
| ToolMisuseBench, original prompt | 87 | 80 | 30 | 96 | not computed | [Structured-feedback metrics][tmb] |
| BFCL, original prompt | 235 | 230 | 64 | 304 | +1.64 [−1.74, +5.26] | [Held-out metrics][bfcl] |

The gate made fewer fallback calls on each reported panel and had at least
as many successes in the observed samples. The RobustBench-TC success
interval is above zero, and the BFCL interval includes zero. The
ToolMisuseBench comparison is descriptive because its interval was not
pre-registered. [RobustBench-TC][rb] · [ToolMisuseBench][tmb] · [BFCL][bfcl]

### 5.3 Repair and the BFCL hybrid

ToolMisuseBench repair and the gate each completed 87 tasks. On BFCL's
original prompt, repair completed 236 faulted turns and the gate completed
235. The paired BFCL gate-versus-repair interval included zero.
[ToolMisuseBench evidence][tmb] · [BFCL evidence][bfcl]

| BFCL hybrid versus gate | Difference (pp) | 95% CI (pp) | Evidence |
| --- | ---: | ---: | --- |
| Original prompt | +6.58 | [+2.53, +11.54] | [Held-out metrics][bfcl] |
| Structured prompt | +8.55 | [+3.57, +14.29] | [Held-out metrics][bfcl] |

![BFCL faulted-turn completions versus fallback calls for both prompt arms](figures/bfcl_policy_tradeoff.png)

**Figure 2.** BFCL primary successes and fallback calls by policy and arm.
The matched-random point is the expected success count at the gate's
fallback budget. Fallback calls omit extra tool attempts and therefore
capture part of total policy cost. [Vector figure](figures/bfcl_policy_tradeoff.pdf) · [BFCL evidence][bfcl]

The hybrid used 88–90 tool attempts per arm–fault stratum, compared with
76 for deterministic repair. Its gain includes the opportunity to recover
after a failed repair. Hybrid-versus-repair comparisons are descriptive
because the preregistration specifies no interval for that contrast.
[BFCL evidence][bfcl] · [Preregistration][bfcl-prereg]

### 5.4 Structured feedback

| Benchmark, structured minus original small-model retry | Difference (pp) | 95% CI (pp) | Evidence |
| --- | ---: | ---: | --- |
| ToolMisuseBench | −15.83 | [−23.28, −8.70] | [Structured-feedback metrics][tmb] |
| BFCL | −6.91 | [−12.17, −1.97] | [Held-out metrics][bfcl] |

BFCL's structured gate needed 121 fallback calls versus 64 in the original
arm. The held-out small-model difference reversed the direction seen in
BFCL development. [Evaluation evidence][bfcl] · [Development evidence][bfcl-dev]

### 5.5 What replicated and what did not

| What replicated | What did not |
| --- | --- |
| The reported recovery gates had paired intervals above zero against matched random on the RobustBench-TC Qwen panel and in the original ToolMisuseBench and BFCL arms. [RobustBench-TC][rb] · [ToolMisuseBench][tmb] · [BFCL][bfcl] | The BFCL structured arm and the static comparisons had intervals that included zero. [BFCL][bfcl] · [RobustBench-TC][rb] |
| The reported gate saved fallback calls on all three panels with equal or higher observed success. [RobustBench-TC][rb] · [ToolMisuseBench][tmb] · [BFCL][bfcl] | A success interval above zero against always-fallback was established only on RobustBench-TC. The BFCL interval included zero, and the ToolMisuseBench interval was not pre-registered. The Llama 3B recovery gate also made every fallback referral. [RobustBench-TC][rb] · [ToolMisuseBench][tmb] · [BFCL][bfcl] |
| Structured feedback reduced small-model retry success on both executable held-out panels. [ToolMisuseBench][tmb] · [BFCL][bfcl] | The favorable BFCL development direction reversed on the held-out split. [BFCL development][bfcl-dev] · [BFCL evaluation][bfcl] |

## 6 Discussion

**When gating helps.** The fixed-budget comparisons indicate that mean
token NLL can select a useful subset of episodes for fallback. That value
depends on which model succeeds on each episode and how many cases remain
after mandatory referrals. The frozen Llama 3B rule referred every episode,
so its model requests and correctness matched always-fallback. BFCL's structured arm
illustrates how a positive estimate can coexist with uncertainty about the
direction of the effect. [RobustBench-TC evidence][rb] · [BFCL evidence][bfcl]

**Repair and the hybrid.** Some faults can be addressed by reissuing the
original call after a transient failure or applying a schema operation
implied by the error. On those episodes a deterministic rule avoids an extra
model request. The two executable panels show that repair is a strong
baseline. BFCL's hybrid keeps a successful repair and can call a model
after a failed repair. Its gains compare whole policies with different
attempt budgets. [ToolMisuseBench evidence][tmb] · [BFCL evidence][bfcl]

**Structured feedback.** Both executable studies showed a held-out decrease
for structured small-model retries. The treatment changes the whole prompt,
so the effects of individual fields remain unresolved. The BFCL development
direction reversed, and the structured gate needed more fallback calls.
[ToolMisuseBench evidence][tmb] · [BFCL development][bfcl-dev] · [BFCL evaluation][bfcl]

**Static routing and calibration.** Static intervals against matched random
included zero. The best held-out reference AUROC was 0.714 against the
project's 0.75 target. The monotonic isotonic map can shift cutoff behavior
and create ties. The replay therefore diagnoses the operating point and tie
handling. [RobustBench-TC evidence][rb] · [Project target](../../docs/PROGRESS.md#known-limitations-to-state-in-the-report) ·
[Calibration evidence][calibration]

## 7 Limitations

- **Endpoint scope.** RobustBench-TC measures reference agreement. The
  executable endpoints use a sandbox or simulator. BFCL's primary result
  covers the faulted turn, with full-conversation success as a secondary
  endpoint. [RobustBench-TC][rb] · [ToolMisuseBench][tmb] · [BFCL][bfcl]
- **Fallback and cost scope.** The fallback comes from the Qwen family.
  Model requests and saved timing or tokens account for part of policy
  cost. Billing and live orchestration overhead were unmeasured.
  [RobustBench-TC results][rb-report] · [ToolMisuseBench evidence][tmb]
- **Benchmark overlap.** BFCL Amendment 1a identifies partial overlap with
  multi-turn variants in the public RobustBench-TC release. The
  RobustBench-TC runs here used single-turn rows, and the BFCL panel was new
  to the documented executed populations. [Amendment 1a][overlap]
- **Collection settings.** vLLM clamped the temperature to 0.01.
  Timing and calibration can depend on serving configuration. The BFCL
  record also documents the nonfatal wrapt startup warning and the
  exact-decimal handling of BFCL MathAPI values.
  [ToolMisuseBench runtime][tmb] · [BFCL preregistration][bfcl-prereg] · [BFCL replay][bfcl-replay]
- **Panel coverage.** ToolMisuseBench exhausted the unused-template budget
  for a fresh replication on the pinned release. BFCL development hints
  can reverse on the held-out split.
  [Template audit](../../docs/evidence/toolmisusebench_v2_feasibility.json) ·
  [BFCL development][bfcl-dev] · [BFCL evaluation][bfcl]
- **Hybrid effort and inference.** The hybrid can make an extra tool
  attempt. Its contrast against repair is descriptive, and the reported
  intervals are pointwise. [BFCL evidence][bfcl] · [Preregistration][bfcl-prereg]

## 8 Conclusion and future work

Post-fault uncertainty gating improved case selection relative to matched
random on the RobustBench-TC Qwen panel and the original-prompt
ToolMisuseBench and BFCL panels. The reported gate reduced fallback calls.
The static comparisons, competitive repair rules, and structured-feedback
declines delimit where the evidence supports gating. Future work can test
a second fallback family, replay calibration when the required archives
are available, and use larger group-separated panels to resolve the
uncertain contrasts. [Cross-benchmark summary](../../docs/REPORT_RESULTS_SUMMARY.md)

## Appendix A. Reproducibility

### A.1 Revisions and replay

| Evidence stream | Pinned revision or commit | Replay and entry point |
| --- | --- | --- |
| RobustBench-TC | Benchmark d5d03180de41eb30a6c796d04a9bfbd9dad85c1d. Verified results commit 3e522183e0f121bd3c8cd0c5ca1b15485b9448ed. | [CPU audit](../../docs/PROGRESS.md#final-development-replay-and-held-out-results) · [Held-out scorer](../../tools/held_out_evaluation_v1/summarize_results.py) · [Kaggle notebook generator](../../tools/held_out_evaluation_v1/build_kaggle_notebook.py) |
| ToolMisuseBench | Project 3e522183e0f121bd3c8cd0c5ca1b15485b9448ed. Evaluator b6ee3412f98d2058ee487e182a72b26c58046d51. | [CPU verification record][tmb-design] · [Kaggle notebook](../../notebooks/UQRoute_TC_Main_Experiments_Kaggle.ipynb) · [Archive and dataset hashes][tmb] |
| BFCL development | f088271ab7802099e77963c01b9f6bf46164023d | [CPU replay record](../../docs/evidence/replay_verification.txt) · [Development notebook](../../notebooks/UQRoute_TC_BFCL_Development_Kaggle.ipynb) |
| BFCL evaluation | feb557341a9b97d88699beb9a066cae28fc29048 | [Exact CPU replay][bfcl-replay] · [Evaluation notebook](../../notebooks/UQRoute_TC_BFCL_Evaluation_Kaggle.ipynb) · [Panel and runtime][bfcl-panel] |

### A.2 Committed evidence fingerprints

The SHA-256 values below cover the exact committed JSON files. The evidence
also records input archive and configuration hashes where available.

| Evidence file | SHA-256 |
| --- | --- |
| [RobustBench-TC held-out metrics][rb] | faf33c02b6ff5596a7e4ba6137c44788297536ed6aff31e824865bba465d0535 |
| [ToolMisuseBench structured-feedback metrics][tmb] | dda8090ab3cb5a8bc309ef5eb96a9380820735a1a73c1657902721f4c7dc9c87 |
| [BFCL development][bfcl-dev] | c28b423f713449260f55630926ec88782b7a4586e5d1a3c1ff561b43324282fb |
| [BFCL evaluation][bfcl] | 8880541c1a4f5bba4fd118d13515cf2e1b249a9e7857a0219ebdc89237c1c532 |
| [Calibration baseline][calibration] | bf677590a011c8fc842862d425261ff5a5cf593d62f7860d33c6fa4abd965fd0 |
| [ToolMisuseBench feasibility audit](../../docs/evidence/toolmisusebench_v2_feasibility.json) | 04bf83fd49ae34e71512fb9594fa78ac995f6b4c878c10d96c4bc6ee4882f4ca |

The [figure script](make_figures.py) reads committed evidence JSONs and
requires the project's analysis extra. From the repository root, run

~~~bash
python paper/capstone_report/make_figures.py
~~~

[rb]: ../../docs/evidence/held_out_summary_metrics_v1.json
[rb-report]: ../../docs/research_track_v1/HELD_OUT_RESULTS_V1.md
[protocol]: ../../docs/config/held_out_protocol_v1.json
[rb-runtime]: ../../docs/config/held_out_recovery_kaggle_t4_fp16_v1.json
[tmb]: ../../docs/evidence/toolmisusebench_structured_feedback_v1.json
[tmb-design]: ../../docs/research_track_v1/TOOLMISUSEBENCH_STRUCTURED_FEEDBACK_V1.md
[bfcl]: ../../docs/evidence/bfcl_evaluation_v1.json
[bfcl-dev]: ../../docs/evidence/bfcl_development_v1.json
[bfcl-panel]: ../../config/bfcl_multiturn_panel_v1.json
[bfcl-prereg]: ../../docs/research_track_v1/BFCL_MULTITURN_RECOVERY_PREREGISTRATION.md
[overlap]: ../../docs/research_track_v1/BFCL_MULTITURN_RECOVERY_PREREGISTRATION.md#amendment-1a-wording-only-pre-run
[bfcl-replay]: ../../docs/evidence/replay_verification_evaluation.txt
[calibration]: ../../docs/evidence/calibration_baseline_v1.json
