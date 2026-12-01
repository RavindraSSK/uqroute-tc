# UQRoute-TC cross-benchmark results

UQRoute-TC tests uncertainty gating at the post-fault recovery moment in tool
calling. After an observed tool fault, the gate uses the small model's retry
uncertainty to select which cases to escalate to a larger model. The study
compares that selection with matched-random escalation at the same fallback call
budget across three benchmarks, two with executable completion. Its contribution
is a controlled comparison of which recovery cases receive fallback, alongside
direct fallback, deterministic repair, and, where tested, a repair-first hybrid.
[RobustBench-TC evidence](evidence/held_out_summary_metrics_v1.json) ·
[ToolMisuseBench evidence](evidence/toolmisusebench_structured_feedback_v1.json) ·
[BFCL evidence](evidence/bfcl_evaluation_v1.json)

## Gate versus matched random

Positive values favor the gate. Each interval comes from the paired analysis
for that benchmark. The BFCL structured-arm interval includes zero, with a
lower bound just below it.

| Benchmark and arm | Difference (pp) | 95% CI (pp) | Evidence |
| --- | ---: | ---: | --- |
| RobustBench-TC, Qwen 7B recovery | +2.91 | [+1.08, +5.04] | [Held-out metrics](evidence/held_out_summary_metrics_v1.json) |
| ToolMisuseBench, original prompt | +2.36 | [+0.56, +4.74] | [Structured-feedback metrics](evidence/toolmisusebench_structured_feedback_v1.json) |
| BFCL, original prompt | +2.75 | [+0.51, +5.27] | [Held-out metrics](evidence/bfcl_evaluation_v1.json) |
| BFCL, structured prompt | +2.86 | [−0.02, +5.80] | [Held-out metrics](evidence/bfcl_evaluation_v1.json) |

## Gate versus always-fallback

RobustBench-TC counts reference matches. ToolMisuseBench counts executed task
completions. BFCL counts executable completion of the faulted turn, including
agreement with the reference result and simulator state. Its full-conversation
endpoint is secondary. The counts are descriptive comparisons within each
benchmark.

| Benchmark and arm | Gate successes | Always-fallback successes | Gate fallback calls | Always-fallback calls | Difference (pp) [95% CI] | Evidence |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| RobustBench-TC, Qwen 7B recovery | 93 | 85 | 203 | 258 | +3.10 [+0.78, +5.43] | [Held-out metrics](evidence/held_out_summary_metrics_v1.json) |
| ToolMisuseBench, original prompt | 87 | 80 | 30 | 96 | not computed | [Structured-feedback metrics](evidence/toolmisusebench_structured_feedback_v1.json) |
| BFCL, original prompt | 235 | 230 | 64 | 304 | +1.64 [−1.74, +5.26] | [Held-out metrics](evidence/bfcl_evaluation_v1.json) |

## Deterministic repair and the live hybrid

Deterministic repair tied the original-prompt gate on ToolMisuseBench at **87
completions**, with no recovery model calls. On BFCL's original arm, repair
completed **236** faulted turns and the gate completed **235**. The paired
BFCL gate-versus-repair interval included zero.
[ToolMisuseBench evidence](evidence/toolmisusebench_structured_feedback_v1.json) ·
[BFCL evidence](evidence/bfcl_evaluation_v1.json)

| BFCL hybrid versus gate | Difference (pp) | 95% CI (pp) | Evidence |
| --- | ---: | ---: | --- |
| Original prompt | +6.58 | [+2.53, +11.54] | [Held-out metrics](evidence/bfcl_evaluation_v1.json) |
| Structured prompt | +8.55 | [+3.57, +14.29] | [Held-out metrics](evidence/bfcl_evaluation_v1.json) |

The hybrid attempts deterministic repair first and can take an additional
tool attempt after a recoverable repair failure. Across each arm and fault it
used **88–90 tool attempts versus 76** for deterministic repair. The extra
attempt opportunity partly explains its gain. The hybrid-versus-repair
comparison is descriptive because the preregistration specifies no interval
for that contrast.
[BFCL evidence](evidence/bfcl_evaluation_v1.json) ·
[Preregistration](research_track_v1/BFCL_MULTITURN_RECOVERY_PREREGISTRATION.md#policies-and-analysis)

## Structured feedback

The structured prompt reduced small-model retry success on both executable
benchmarks. The ToolMisuseBench contrast uses all evaluation tasks. The BFCL
contrast uses exposed recoverable episodes and weights recoverable faults
equally.

| Benchmark, structured minus original small-model retry | Difference (pp) | 95% CI (pp) | Evidence |
| --- | ---: | ---: | --- |
| ToolMisuseBench | −15.83 | [−23.28, −8.70] | [Structured-feedback metrics](evidence/toolmisusebench_structured_feedback_v1.json) |
| BFCL | −6.91 | [−12.17, −1.97] | [Held-out metrics](evidence/bfcl_evaluation_v1.json) |

The BFCL structured gate used **121 fallback calls**, compared with **64**
for the original-prompt gate. The BFCL held-out decline also reversed the
direction of the small-model contrast in development.
[BFCL evaluation evidence](evidence/bfcl_evaluation_v1.json) ·
[BFCL development evidence](evidence/bfcl_development_v1.json)

## What did not work

- The static RobustBench-TC gates showed no clear gain over matched random.
  The paired intervals included zero. [Held-out metrics](evidence/held_out_summary_metrics_v1.json)
- The frozen Llama 3B recovery rule referred every episode, so its decisions
  matched always-fallback. [Held-out metrics](evidence/held_out_summary_metrics_v1.json)
- The best held-out reference-panel AUROC was **0.714**, below the documented
  **0.75** project target. [Held-out metrics](evidence/held_out_summary_metrics_v1.json) ·
  [Project target](PROGRESS.md#known-limitations-to-state-in-the-report)
- In the isotonic calibration analysis, the monotonic map preserved score order
  apart from ties. Routing changes reflect the operating point and tie handling.
  [Calibration evidence](evidence/calibration_baseline_v1.json)

## What replicated and what did not

| What replicated | What did not |
| --- | --- |
| The Qwen recovery gate on RobustBench-TC and the original-prompt gates on ToolMisuseBench and BFCL had paired intervals above zero against matched random. [RobustBench-TC](evidence/held_out_summary_metrics_v1.json) · [ToolMisuseBench](evidence/toolmisusebench_structured_feedback_v1.json) · [BFCL](evidence/bfcl_evaluation_v1.json) | The BFCL structured gate's interval included zero, and the static gates had no clear advantage over matched random. [BFCL](evidence/bfcl_evaluation_v1.json) · [RobustBench-TC](evidence/held_out_summary_metrics_v1.json) |
| The recovery gate made fewer fallback calls than always-fallback on every benchmark (203 vs 258, 30 vs 96, 64 vs 304) with equal or higher success. The success difference was significant on RobustBench-TC (+3.10 [+0.78, +5.43]) but not on BFCL (+1.64 [−1.74, +5.26]). ToolMisuseBench: interval not pre-registered. [RobustBench-TC](evidence/held_out_summary_metrics_v1.json) · [ToolMisuseBench](evidence/toolmisusebench_structured_feedback_v1.json) · [BFCL](evidence/bfcl_evaluation_v1.json) | The Llama recovery rule did not preserve those savings. It made the same referrals as always-fallback. [RobustBench-TC](evidence/held_out_summary_metrics_v1.json) |
| Structured feedback hurt the small-model retry in both held-out executable evaluations. [ToolMisuseBench](evidence/toolmisusebench_structured_feedback_v1.json) · [BFCL](evidence/bfcl_evaluation_v1.json) | The favorable direction of BFCL's development small-model contrast did not carry into held-out evaluation. [BFCL development](evidence/bfcl_development_v1.json) · [BFCL evaluation](evidence/bfcl_evaluation_v1.json) |

## Limitations

- **Endpoints.** RobustBench-TC measures reference agreement. ToolMisuseBench
  evaluates an executable sandbox, and BFCL evaluates executable tool calls
  in a simulator. Each result is scoped to its evaluation environment.
  [RobustBench-TC](evidence/held_out_summary_metrics_v1.json) ·
  [ToolMisuseBench](evidence/toolmisusebench_structured_feedback_v1.json) ·
  [BFCL](evidence/bfcl_evaluation_v1.json)
- **Fallback family.** The evaluation uses the Qwen fallback family, so
  transfer to another family is unmeasured.
  [Held-out configuration](config/held_out_protocol_v1.json) ·
  [ToolMisuseBench model profiles](evidence/toolmisusebench_structured_feedback_v1.json) ·
  [BFCL model profiles](../config/bfcl_multiturn_panel_v1.json)
- **Cost.** Efficiency covers model requests and recorded request usage and
  timing where available. Billing, GPU allocation charges, and live execution
  overhead were unmeasured.
  [Held-out metrics](evidence/held_out_summary_metrics_v1.json) ·
  [ToolMisuseBench request evidence](evidence/toolmisusebench_structured_feedback_v1.json)
- **BFCL partial overlap.** Amendment 1a documents related multi-turn variants
  in the public RobustBench-TC release. The RobustBench-TC runs in this study
  used single-turn rows. The release overlap limits benchmark independence.
  [Overlap audit](../config/bfcl_multiturn_panel_v1.json) ·
  [Amendment 1a](research_track_v1/BFCL_MULTITURN_RECOVERY_PREREGISTRATION.md#amendment-1a-wording-only-pre-run)
- **Temperature.** vLLM clamped temperature to **0.01** for these serving
  profiles. [Held-out configuration](config/held_out_protocol_v1.json) ·
  [ToolMisuseBench runtime](evidence/toolmisusebench_structured_feedback_v1.json) ·
  [BFCL replay record](evidence/replay_verification_evaluation.txt)
- **Template reuse.** ToolMisuseBench's unused-template budget was exhausted
  for a fresh replication on the pinned release. The feasible-looking panel
  reused earlier initial prompts.
  [Feasibility audit](evidence/toolmisusebench_v2_feasibility.json)
- **Development versus held out.** Development-only hints can reverse, as
  happened with BFCL structured feedback.
  [Development evidence](evidence/bfcl_development_v1.json) ·
  [Held-out evidence](evidence/bfcl_evaluation_v1.json)
- **Hybrid effort.** The hybrid's extra tool attempt makes its completion
  gain a comparison of whole policies with different attempt budgets.
  [BFCL evidence](evidence/bfcl_evaluation_v1.json)

## Related work

Ramírez, Birch, and Titov use uncertainty from a small model's generated
output to guide two-tier model selection without an auxiliary router. ReDAct
uses a calibrated threshold to defer uncertain decisions in embodied agent
trajectories. These studies establish that small-model uncertainty can guide
selective fallback in different settings. UQRoute-TC narrows the decision to
the retry after an observed tool fault and tests the value of case selection
against random escalation at a matched fallback budget.
[Ramírez et al., COLM](https://openreview.net/forum?id=T9cOYH0wGF) ·
[ReDAct preprint](https://arxiv.org/abs/2604.07036)

UCCI fits an isotonic error-probability map and chooses an escalation
threshold by constrained cost optimization. UQRoute-TC's calibration baseline
uses a monotonic map as an operating-point diagnostic and keeps its main
comparison tied to the frozen recovery rule. Mapes et al. analyze
embedding-based tool-call routers under distribution shift on BFCL and use
validity checks on generated calls as a runtime verification signal. In
UQRoute-TC, call usability can trigger mandatory referral when the retry
cannot be used, and uncertainty ranks the remaining recovery cases for
optional referral.
[UCCI preprint](https://arxiv.org/abs/2605.18796) ·
[When Lightweight Routers Fail](https://neurips.cc/virtual/2026/loc/atlanta/170676) ·
[Calibration evidence](evidence/calibration_baseline_v1.json) ·
[Recovery preregistration](research_track_v1/BFCL_MULTITURN_RECOVERY_PREREGISTRATION.md#policies-and-analysis)

Baral and Sigdel's ToolMisuseBench supplies a deterministic fault-injection
sandbox and an executable repair baseline. UQRoute-TC uses that benchmark to
test escalation at matched budgets and to compare model-based recovery with
deterministic repair. Kaynar, Yan, and Kingsford examine silent failures after
tool faults and use a monitor to verify agent answers against tool outputs.
Their work studies detection and oversight when a faulted payload may look
valid. UQRoute-TC studies the selection of a recovery model after the fault
has been exposed.
[ToolMisuseBench, REALM](https://aclanthology.org/2026.realm-1.28/) ·
[When Tools Fail, Agents Fabricate](https://neurips.cc/virtual/2026/loc/sydney/173038)
