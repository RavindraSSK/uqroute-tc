# UQRoute-TC capstone defense outline

## 1. Can a small model recover reliably after a tool fault?

- Tool calls can select the wrong tool, send invalid arguments, or fail during execution.
- Referring every recovery episode to a larger model increases fallback calls.
- UQRoute-TC tests whether uncertainty can help choose which episodes to refer.

**Speaker notes**

Introduce the project as a study of routing decisions for tool-using language models. Ask which failures warrant a larger model once the system has seen a tool error. The main comparison separates the effect of selecting cases from the effect of having access to a fallback.

**Figure reference**

Use the tool-call and fault sequence described in the [report introduction](../capstone_report/report.md#1-introduction).

## 2. The recovery moment starts after a fault

- Start from the same initial call and observed fault for every policy.
- A recoverable fault allows a new proposal under the recovery policy.
- An authorization denial ends the episode.

**Speaker notes**

Walk through a server rejecting a call after a schema change. The fault creates a new decision with more context than the initial request. The small model can attempt a corrected call, and the router then chooses whether to use that proposal or escalate. Eligibility is decided before scoring, so high uncertainty cannot override a terminal authorization denial.

**Figure reference**

Use a sequence diagram based on [Report §3.1](../capstone_report/report.md#31-post-fault-uncertainty-gate).

## 3. The gate compares retry NLL with a frozen cutoff

- Qwen 7B proposes a retry. Mean token negative log-likelihood (NLL) scores that proposal.
- An unusable retry or unavailable score triggers mandatory referral on an eligible episode.
- A usable score above the cutoff triggers optional referral to Qwen 14B. A tie stays with 7B.
- Cutoffs were selected on development data and frozen before held-out evaluation.

**Speaker notes**

Explain mean token NLL as the average negative log probability of the generated tokens. A higher value means the model assigned lower average probability to its own output. In ToolMisuseBench and BFCL, the optional referral target was the upper quarter of usable, scored development retries for each prompt arm. The realized held-out referral rate can differ.

**Figure reference**

Use the [gate equation and cutoff rule in Report §3.1](../capstone_report/report.md#31-post-fault-uncertainty-gate).

## 4. Matched random holds the referral budget fixed

- Preserve the gate's mandatory referrals.
- Use the same optional referral count within each study's comparison strata.
- Assign those optional calls without scores and compare paired recovery outcomes.

**Speaker notes**

For example, if the gate refers four of twenty usable retries in a stratum, the random policy also refers four. This controls access to Qwen 14B so the comparison measures the value of the gate's selection. The executable studies use the expected outcome over matched selections, which can yield a fractional success count.

**Figure reference**

Use the [matched-random assignment and expected-outcome equation in Report §3.2](../capstone_report/report.md#32-matched-random-and-always-fallback).

## 5. Three benchmarks test different recovery endpoints

- RobustBench-TC scores agreement with the clean-anchor reference call.
- ToolMisuseBench scores executable sandbox task completion.
- BFCL multi-turn scores recovery of the faulted turn and tracks full-conversation completion separately.

**Speaker notes**

Explain which result can be called executable success and which is reference agreement. BFCL's primary endpoint requires the action to execute and match the reference result and simulator state. The completed turn does not guarantee the later turns will finish. The results use held-out groups defined separately for each benchmark.

**Figure reference**

Use the [benchmark and endpoint table in Report §4.1](../capstone_report/report.md#41-benchmarks-and-endpoints).

## 6. The recovery gate beats matched random in three comparisons

- RobustBench-TC, Qwen 7B recovery, improved by 2.91 percentage points.
- Original ToolMisuseBench and original BFCL improved by 2.36 and 2.75 points.
- The BFCL structured estimate was +2.86 points. Its 95% interval included zero.

**Speaker notes**

Read the forest plot relative to its vertical zero line. The first three intervals sit above zero. The BFCL structured interval runs from −0.02 to +5.80 points, so that arm is inconclusive at the reported interval. Keep the endpoint names visible because the first row is reference agreement and the executable rows score successful recovery.

**Figure reference**

[Figure 1. Gate versus matched random](../capstone_report/figures/gate_vs_matched_random.png)

## 7. The gate uses fewer fallback calls than always-fallback

- The gate spent fewer large-model calls in each comparison.
- Observed successes were higher in each row.
- The paired interval cleared zero for RobustBench-TC. BFCL was inconclusive, and the ToolMisuseBench interval was not pre-registered.

| Benchmark and arm | Gate successes | Always-fallback successes | Gate fallback calls | Always-fallback calls |
| --- | ---: | ---: | ---: | ---: |
| RobustBench-TC, Qwen 7B recovery | 93 | 85 | 203 | 258 |
| ToolMisuseBench, original | 87 | 80 | 30 | 96 |
| BFCL, original | 235 | 230 | 64 | 304 |

**Speaker notes**

Point to BFCL's 64 versus 304 fallback calls as an example of the request reduction. Explain that the table counts calls to the larger model. It does not capture billing or the full serving and tool-execution cost of each policy.

**Figure reference**

Adapted from the [always-fallback comparison in Report §5.2](../capstone_report/report.md#52-gate-versus-always-fallback).

## 8. Where the gate's gain comes from

- Original prompt, versus 7B alone. Referrals rescued 22 failures and lost 2 successes, a net gain of 20.
- Original prompt, versus always-14B. Keeping 7B avoided 13 failures and missed 8 rescues, a net gain of 5.
- Structured prompt. The corresponding gains were 35 and 2.

| Prompt arm | Gate decision | Both succeed | 14B only | 7B only | Both fail |
| --- | --- | ---: | ---: | ---: | ---: |
| Original | Mandatory referral | 0 | 11 | 0 | 1 |
| Original | Optional referral | 17 | 11 | 2 | 22 |
| Original | Kept 7B | 183 | 8 | 13 | 36 |
| Structured | Mandatory referral | 0 | 23 | 0 | 9 |
| Structured | Optional referral | 31 | 21 | 9 | 28 |
| Structured | Kept 7B | 143 | 9 | 11 | 20 |

**Speaker notes**

Read each row against the alternative policy. When the gate refers, 14B-only successes are rescues and 7B-only successes are harms. When it keeps 7B, the same columns identify missed rescues and avoided harms. Both candidates succeeded on 17 of 52 original-arm optional referrals, so those escalations were unnecessary for faulted-turn success in hindsight. Each arm has 304 exposed recoverable episodes.

**Figure reference**

[BFCL decision breakdown in Report §5.2](../capstone_report/report.md#bfcl-decision-breakdown), reproduced from the [verified paired outcomes](../../docs/evidence/bfcl_decision_breakdown_v1.json).

## 9. Repair is competitive, and the hybrid can try again

- Deterministic repair reaches 87 successes on ToolMisuseBench and 236 on original BFCL, compared with 87 and 235 for the gate.
- The BFCL hybrid attempts repair first. If a repair fails recoverably, it can route a retry from the new state.
- Hybrid-minus-gate gains were +6.58 points for the original arm and +8.55 for the structured arm. The hybrid could make an extra tool attempt.

**Speaker notes**

Use a known schema mismatch to explain why deterministic repair can be sufficient without requesting a model. The hybrid improvement includes an additional recovery opportunity. Its horizontal position on Figure 2 counts fallback calls only. The hybrid-versus-repair comparison is descriptive because that contrast had no preregistered interval.

**Figure reference**

[Figure 2. BFCL successes versus fallback calls](../capstone_report/figures/bfcl_policy_tradeoff.png)

## 10. Structured feedback reduced small-model retry success

- The structured prompt added the attempted call and a schema diagnostic.
- Held-out Qwen 7B retry success fell by 15.83 points on ToolMisuseBench and 6.91 on BFCL.
- In BFCL, the structured gate used 121 fallback calls compared with 64 for the original gate.

**Speaker notes**

Both small-model retry intervals for structured minus original were below zero. The held-out BFCL result reversed the favorable development direction. Interpret this as a result for the tested prompt and model. Avoid attributing it to a single field, because the design compared prompt arms with multiple additions.

**Figure reference**

[Structured-feedback comparisons in Report §5.4](../capstone_report/report.md#54-structured-feedback)

## 11. Error-ranking signal did not establish a static routing gain

- RQ1 found held-out error-ranking signal. The best perturbed reference-panel AUROC was 0.714.
- Transfer varied on ToolEyes. Qwen 7B achieved 0.691 and Llama 3B was at chance.
- RQ2 found no clear improvement over matched random for static pre-execution routing.

**Speaker notes**

Explain that AUROC measures how well the score orders errors relative to successes across thresholds. A good ranking of small-model errors can include cases the fallback cannot fix. The matched-budget comparison separately tests which errors become recoverable when routed. The held-out static intervals included zero.

**Figure reference**

Use the AUROC table and static comparison in the [report's proposal research questions](../capstone_report/report.md#research-questions-from-the-proposal).

## 12. Replay a rescue and a smart keep

- **Rescue** (`multi_turn_base_107`, schema drift). The 7B retry failed, and NLL 0.01598 exceeded the 0.01029 cutoff. The gate referred to 14B, which recovered.
- **Smart keep** (`multi_turn_base_100`, adversarial error). NLL 0.00178 was below the cutoff. The gate kept the successful 7B retry, and the cached 14B alternative failed.
- Both candidates succeeded on 17 of 52 original-arm optional referrals. Those escalations were unnecessary for faulted-turn success in hindsight.

**Speaker notes**

Use the Featured examples selector to switch from the default rescue to the smart keep. Point to the score, cutoff, and two saved policy outcomes in each case. Both examples use the original prompt arm and replay verified outcomes without live inference. The decision breakdown shows how often each pattern occurred beyond these two cases.

**Figure reference**

[Figure 3. Default rescue in the BFCL recovery replay](../capstone_report/figures/demo_replay.png)

## 13. What the evidence supports and what to test next

- Post-fault selection helped at a matched fallback budget on the reported RobustBench-TC and original executable panels.
- Reference agreement, simulator outcomes, partial benchmark overlap, and one fallback family limit generalization.
- Test a second fallback family, replay calibration when required archives are available, and expand group-separated panels.

**Speaker notes**

Close with the distinction between predictive uncertainty, static routing, and post-fault recovery. Emphasize that fewer fallback calls do not measure billing and that the hybrid uses a different tool-attempt budget. Larger held-out panels and a second fallback family would test whether the observed recovery gains persist under different deployment conditions.

**Figure reference**

Return to [Figure 1](../capstone_report/figures/gate_vs_matched_random.png) alongside the [limitations and future work in Report §§7–8](../capstone_report/report.md#7-limitations).
