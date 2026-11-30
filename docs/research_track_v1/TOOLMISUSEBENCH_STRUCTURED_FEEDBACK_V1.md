# Structured feedback for tool-call recovery

On 120 ToolMisuseBench evaluation tasks, the structured-feedback prompt reduced
Qwen 7B recovery from **80/120 (66.7%)** to **61/120 (50.8%)**. The paired difference
was **−15.83 percentage points** (95% interval **−23.28 to −8.70**). The original
prompt's uncertainty gate completed **87/120** tasks with 30 fallback calls.
Deterministic repair also completed **87/120**, with zero model calls after the
initial action.

## Experiment design

The experiment used the ToolMisuseBench v0.2 large sandbox. Each paired trial
shared one initial Qwen 7B action. The control arm used the original recovery
prompt. The structured arm appended the attempted action, the observed error
code, and a diagnostic comparison against the exposed tool schema. The
simulator evaluated executable task completion. Each model arm could make one
recovery attempt. Authorization denials were terminal.

The study froze both mean-token negative log-likelihood (NLL) cutoffs on **60
development tasks** before running the **120 evaluation tasks**. Development
and evaluation wording templates were disjoint. The evaluation panel contained
15 wording templates, four domains, and 24 tasks in each of five fault
categories. All 120 evaluation tasks had an observed injected fault and 96
were eligible for a retry. Both gates referred otherwise eligible retries
with a missing action or NLL, then applied their development-only cutoff to the
remaining retries. Matched random routing preserves mandatory referrals and
matches optional referral counts within each domain and fault stratum. The
reported random baseline is the expected number of completions under those
assignments. Paired intervals use 2,000 bootstrap draws with seed 42 and
resample wording templates within each domain.

## Recovery outcomes

| Policy | Completed / 120 | Completion rate | 14B fallback calls |
| --- | ---: | ---: | ---: |
| Original prompt, Qwen 7B retry | 80 | 66.7% | 0 |
| Structured prompt, Qwen 7B retry | 61 | 50.8% | 0 |
| Original prompt, direct 14B fallback | 80 | 66.7% | 96 |
| Structured prompt, direct 14B fallback | 76 | 63.3% | 96 |
| Original prompt, uncertainty gate | 87 | 72.5% | 30 |
| Structured prompt, uncertainty gate | 72 | 60.0% | 30 |
| Deterministic repair | 87 | 72.5% | 0 |

The original retry alone completed 20 tasks where the structured retry failed.
The structured retry alone completed one where the original failed. The largest
drop occurred on rate-limit tasks, from **22/24 to 12/24**. Structured 7B retries
used **40,174** prompt tokens across 96 requests, up **34.5%** from **29,874**.

| Fault category | Tasks | Original 7B retry | Structured 7B retry | Deterministic repair |
| --- | ---: | ---: | ---: | ---: |
| Adversarial error | 24 | 21 | 18 | 23 |
| Authorization denial | 24 | 0 | 0 | 0 |
| Rate limit | 24 | 22 | 12 | 22 |
| Schema drift | 24 | 18 | 16 | 21 |
| Timeout | 24 | 19 | 15 | 21 |

The original-prompt gate gained **2.36 points** over matched random routing
(95% interval **0.56 to 4.74**). The structured-prompt gate gained **1.58
points** (95% interval **−2.08 to 5.62**). Both used 30 fallback calls. The
original-prompt gate and deterministic repair tied in total completions, with
the repair rules requiring only the shared initial model action. These results
apply to the tested prompts, models, rules, and sandbox panel. The primary
contrast measures the whole prompt change.

## Verification and reproduction

The Kaggle run used Qwen2.5-7B-Instruct in FP16 and a Qwen2.5-14B-Instruct-AWQ
fallback on a T4 ×2 session. The runner requested a temperature of 0.001. Both
vLLM servers applied a minimum of 0.01, as recorded in the logs.

The CPU replay verified **780 stage records** against the pinned task manifest,
recomputed parsed calls and token scores from saved responses, and reproduced
sandbox outcomes, development cutoffs, and aggregate intervals. It matched all
**660 model responses** to successful server log entries. The Qwen 7B log
recorded shutdown errors after its final successful response.

- [Verified metrics and provenance](../evidence/toolmisusebench_structured_feedback_v1.json) includes exact cutoffs, model and dataset revisions, and SHA-256 fingerprints.
- [Kaggle experiment notebook](../../notebooks/UQRoute_TC_Main_Experiments_Kaggle.ipynb) contains the pinned runner and frozen panel manifest. Use a T4 ×2 runtime with internet access to rerun the experiment.
- The raw archive is `uqroute_main_complete_20261130_080544_272702.zip`. The aggregate evidence file records its SHA-256.
