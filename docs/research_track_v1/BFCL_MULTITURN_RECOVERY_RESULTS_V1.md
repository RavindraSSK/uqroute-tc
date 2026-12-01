# BFCL multi-turn recovery results

The original-prompt NLL gate improved faulted-turn completion over matched random by **+2.75 pp** (95% CI +0.51 to +5.27). The structured gate gained **+2.86 pp** (95% CI −0.02 to +5.80). The structured interval reaches slightly below zero.

The transient held-out evaluation at `feb5573` used the frozen development cutoffs. Independent CPU replay reproduced the rows, summary and completion decision exactly. See the [evaluation evidence](../evidence/bfcl_evaluation_v1.json) and [replay record](../evidence/replay_verification_evaluation.txt).

## Exposure and endpoints

Each arm had **304 exposed recoverable episodes** across the four fault strata. Primary success requires successful execution of the faulted turn and matching reference results and simulator state. The secondary endpoint requires primary success followed by full-conversation success under the shared continuation budget. Both rates use the exposed recoverable episodes as the denominator.

| Fault | Prompt arm | Planned | Exposed | Unparsed initial call |
| --- | --- | --- | --- | --- |
| Schema drift | Original | 78 | 76 | 2 |
| Schema drift | Structured | 78 | 76 | 2 |
| Rate limit | Original | 78 | 76 | 2 |
| Rate limit | Structured | 78 | 76 | 2 |
| Timeout | Original | 78 | 76 | 2 |
| Timeout | Structured | 78 | 76 | 2 |
| Adversarial error | Original | 78 | 76 | 2 |
| Adversarial error | Structured | 78 | 76 | 2 |

An unparsed initial call prevented fault exposure. Those episodes are outside the recovery metric denominators.

**Authorization controls.** All **152/152** exposed arm-level denials terminated without retry or state change. Each arm exposed 76 of 78 planned controls. The two arm-level records for a case share its single control path. The summary records 78 shared control cases.

## Policy totals by arm

Counts sum the exposed fault strata. Rates are the equally weighted fault averages. Matched random entries are expected values at the gate’s fallback budget within each fault. The analytical oracle is the union of saved model successes. Its call and attempt counts are unavailable in the summary.

| Prompt arm | Policy | Primary successes (rate) | Full-conversation successes (rate) | Tool attempts | 7B retry calls | 14B fallback calls |
| --- | --- | --- | --- | --- | --- | --- |
| Original | 7B retry | 215 (70.72%) | 36 (11.84%) | 292 | 304 | 0 |
| Original | Always 14B | 230 (75.66%) | 43 (14.14%) | 301 | 0 | 304 |
| Original | NLL gate | 235 (77.30%) | 41 (13.49%) | 303 | 304 | 64 |
| Original | Matched random | 226.63 (74.55%) | 39.74 (13.07%) | 303.47 | 304 | 64 |
| Original | Deterministic repair | 236 (77.63%) | 44 (14.47%) | 304 | 0 | 0 |
| Original | Live hybrid | 255 (83.88%) | 46 (15.13%) | 357 | 56 | 47 |
| Original | Saved-model oracle | 245 (80.59%) | 44 (14.47%) | — | — | — |
| Structured | 7B retry | 194 (63.82%) | 36 (11.84%) | 272 | 304 | 0 |
| Structured | Always 14B | 227 (74.67%) | 40 (13.16%) | 299 | 0 | 304 |
| Structured | NLL gate | 229 (75.33%) | 41 (13.49%) | 302 | 304 | 121 |
| Structured | Matched random | 220.29 (72.46%) | 41.15 (13.54%) | 302.54 | 304 | 121 |
| Structured | Deterministic repair | 236 (77.63%) | 44 (14.47%) | 304 | 0 | 0 |
| Structured | Live hybrid | 255 (83.88%) | 48 (15.79%) | 357 | 56 | 47 |
| Structured | Saved-model oracle | 247 (81.25%) | 45 (14.80%) | — | — | — |

## Pre-registered paired comparisons

Cells show completion differences in percentage points with 95% paired percentile CIs. Each interval uses 2,000 connected-group bootstrap draws. The overall contrast weights the recoverable faults equally.

| Comparison | Overall | Schema drift | Rate limit | Timeout | Adversarial error |
| --- | --- | --- | --- | --- | --- |
| Original, NLL gate − Matched random | +2.75 [+0.51, +5.27] | +4.87 [+0.92, +9.59] | −0.48 [−1.20, 0.00] | +1.19 [−3.02, +5.09] | +5.42 [+0.88, +10.37] |
| Original, NLL gate − Always 14B | +1.64 [−1.74, +5.26] | −1.32 [−6.41, +2.67] | −2.63 [−6.58, 0.00] | 0.00 [−5.26, +5.26] | +10.53 [+2.56, +18.92] |
| Original, NLL gate − Deterministic repair | −0.33 [−4.55, +3.77] | +1.32 [−5.26, +8.11] | 0.00 [0.00, 0.00] | +1.32 [−4.11, +6.76] | −3.95 [−12.16, +4.05] |
| Original, Live hybrid − NLL gate | +6.58 [+2.53, +11.54] | +3.95 [−2.63, +10.81] | +3.95 [0.00, +8.22] | +6.58 [+1.33, +12.99] | +11.84 [+2.70, +21.05] |
| Structured, NLL gate − Matched random | +2.86 [−0.02, +5.80] | +1.96 [−1.19, +5.83] | −1.32 [−3.46, 0.00] | +1.97 [−3.95, +8.22] | +8.84 [+2.23, +15.43] |
| Structured, NLL gate − Always 14B | +0.66 [−2.60, +3.67] | −2.63 [−9.21, +3.70] | −1.32 [−4.05, 0.00] | 0.00 [−5.26, +5.26] | +6.58 [−1.30, +14.47] |
| Structured, NLL gate − Deterministic repair | −2.30 [−7.57, +2.88] | −5.26 [−12.82, +1.35] | +1.32 [0.00, +4.00] | +1.32 [−5.41, +7.89] | −6.58 [−17.57, +3.85] |
| Structured, Live hybrid − NLL gate | +8.55 [+3.57, +14.29] | +11.84 [+5.26, +19.48] | +5.26 [+1.30, +10.81] | +5.26 [−1.33, +12.82] | +11.84 [+1.35, +22.97] |
| Structured − original, 7B retry | −6.91 [−12.17, −1.97] | −2.63 [−8.97, +3.85] | −14.47 [−26.03, −2.67] | −1.32 [−9.21, +5.56] | −9.21 [−18.67, −1.28] |

## Per-fault policy results

Each arm and fault has 76 exposed recoverable episodes.

### Original prompt

| Fault | Policy | Primary successes | Full-conversation successes | Tool attempts | 7B retry calls | 14B fallback calls |
| --- | --- | --- | --- | --- | --- | --- |
| Schema drift | 7B retry | 54 | 9 | 74 | 76 | 0 |
| Schema drift | Always 14B | 61 | 12 | 75 | 0 | 76 |
| Schema drift | NLL gate | 60 | 11 | 76 | 76 | 18 |
| Schema drift | Matched random | 56.30 | 9.65 | 75.78 | 76 | 18 |
| Schema drift | Deterministic repair | 59 | 11 | 76 | 0 | 0 |
| Schema drift | Live hybrid | 63 | 11 | 88 | 14 | 13 |
| Schema drift | Saved-model oracle | 62 | 12 | — | — | — |
| Rate limit | 7B retry | 49 | 8 | 66 | 76 | 0 |
| Rate limit | Always 14B | 61 | 11 | 76 | 0 | 76 |
| Rate limit | NLL gate | 59 | 11 | 76 | 76 | 22 |
| Rate limit | Matched random | 59.36 | 11 | 76 | 76 | 22 |
| Rate limit | Deterministic repair | 59 | 11 | 76 | 0 | 0 |
| Rate limit | Live hybrid | 62 | 11 | 89 | 14 | 9 |
| Rate limit | Saved-model oracle | 61 | 11 | — | — | — |
| Timeout | 7B retry | 59 | 10 | 76 | 76 | 0 |
| Timeout | Always 14B | 60 | 11 | 75 | 0 | 76 |
| Timeout | NLL gate | 60 | 10 | 76 | 76 | 7 |
| Timeout | Matched random | 59.09 | 10.09 | 75.91 | 76 | 7 |
| Timeout | Deterministic repair | 59 | 11 | 76 | 0 | 0 |
| Timeout | Live hybrid | 65 | 12 | 90 | 14 | 12 |
| Timeout | Saved-model oracle | 63 | 11 | — | — | — |
| Adversarial error | 7B retry | 53 | 9 | 76 | 76 | 0 |
| Adversarial error | Always 14B | 48 | 9 | 75 | 0 | 76 |
| Adversarial error | NLL gate | 56 | 9 | 75 | 76 | 17 |
| Adversarial error | Matched random | 51.88 | 9 | 75.78 | 76 | 17 |
| Adversarial error | Deterministic repair | 59 | 11 | 76 | 0 | 0 |
| Adversarial error | Live hybrid | 65 | 12 | 90 | 14 | 13 |
| Adversarial error | Saved-model oracle | 59 | 10 | — | — | — |

### Structured prompt

| Fault | Policy | Primary successes | Full-conversation successes | Tool attempts | 7B retry calls | 14B fallback calls |
| --- | --- | --- | --- | --- | --- | --- |
| Schema drift | 7B retry | 52 | 10 | 76 | 76 | 0 |
| Schema drift | Always 14B | 57 | 10 | 72 | 0 | 76 |
| Schema drift | NLL gate | 55 | 10 | 74 | 76 | 23 |
| Schema drift | Matched random | 53.51 | 10 | 74.79 | 76 | 23 |
| Schema drift | Deterministic repair | 59 | 11 | 76 | 0 | 0 |
| Schema drift | Live hybrid | 64 | 12 | 90 | 14 | 12 |
| Schema drift | Saved-model oracle | 59 | 11 | — | — | — |
| Rate limit | 7B retry | 38 | 5 | 45 | 76 | 0 |
| Rate limit | Always 14B | 61 | 11 | 76 | 0 | 76 |
| Rate limit | NLL gate | 60 | 11 | 76 | 76 | 46 |
| Rate limit | Matched random | 61 | 11 | 76 | 76 | 46 |
| Rate limit | Deterministic repair | 59 | 11 | 76 | 0 | 0 |
| Rate limit | Live hybrid | 64 | 12 | 89 | 14 | 10 |
| Rate limit | Saved-model oracle | 62 | 11 | — | — | — |
| Timeout | 7B retry | 58 | 11 | 76 | 76 | 0 |
| Timeout | Always 14B | 60 | 11 | 75 | 0 | 76 |
| Timeout | NLL gate | 60 | 10 | 76 | 76 | 19 |
| Timeout | Matched random | 58.50 | 11 | 75.75 | 76 | 19 |
| Timeout | Deterministic repair | 59 | 11 | 76 | 0 | 0 |
| Timeout | Live hybrid | 64 | 12 | 89 | 14 | 12 |
| Timeout | Saved-model oracle | 66 | 12 | — | — | — |
| Adversarial error | 7B retry | 46 | 10 | 75 | 76 | 0 |
| Adversarial error | Always 14B | 49 | 8 | 76 | 0 | 76 |
| Adversarial error | NLL gate | 54 | 10 | 76 | 76 | 33 |
| Adversarial error | Matched random | 47.28 | 9.15 | 76 | 76 | 33 |
| Adversarial error | Deterministic repair | 59 | 11 | 76 | 0 | 0 |
| Adversarial error | Live hybrid | 63 | 12 | 89 | 14 | 13 |
| Adversarial error | Saved-model oracle | 60 | 11 | — | — | — |

## Gate versus matched random across studies

| Benchmark and comparison arm | Effect (pp) | 95% CI (pp) | Evidence |
| --- | --- | --- | --- |
| RobustBench-TC, Qwen 7B recovery | +2.91 | [+1.08, +5.04] | [Held-out results](HELD_OUT_RESULTS_V1.md) |
| ToolMisuseBench, original prompt | +2.36 | [+0.56, +4.74] | [Structured feedback results](TOOLMISUSEBENCH_STRUCTURED_FEEDBACK_V1.md) |
| BFCL, original prompt | +2.75 | [+0.51, +5.27] | [Evaluation evidence](../evidence/bfcl_evaluation_v1.json) |
| BFCL, structured prompt | +2.86 | [−0.02, +5.80] | [Evaluation evidence](../evidence/bfcl_evaluation_v1.json) |

The studies use different recovery settings, populations and completion criteria. The table reports their study-specific contrasts.

## Interpretation and caveats

- The live hybrid can use an additional post-fault tool attempt. It used **88–90 attempts versus 76** for deterministic repair in each arm–fault stratum. Its gain partly reflects that additional attempt opportunity.
- Hybrid versus repair is descriptive only. Hybrid completed **255 versus 236** faulted turns in each arm (+6.25 pp). The pre-registration specifies no paired interval for this contrast.
- The structured-minus-original difference for 7B retry completion was **−6.91 pp** (95% CI −12.17 to −1.97), reversing the development hint.
- The vLLM server clamped the requested temperature of 0.001 to 0.01. The runtime emitted a `wrapt` import warning from `sitecustomize`. BFCL MathAPI `mpf` values are stored as tagged exact-decimal strings so state and result comparisons preserve exact values. See the [replay record](../evidence/replay_verification_evaluation.txt) and [preflight implementation note](BFCL_MULTITURN_RECOVERY_PREREGISTRATION.md#evaluation-cpu-preflight-implementation-note-before-model-evaluation).
- Amendment 1a scopes BFCL to cases that were new to the documented executed panels. BFCL is a partially overlapping benchmark because the public RobustBench-TC release includes perturbed variants of many BFCL multi-turn cases. Our RobustBench-TC study used only single-turn rows. See [Amendment 1a](BFCL_MULTITURN_RECOVERY_PREREGISTRATION.md#amendment-1a-wording-only-pre-run).
