# UQRoute-TC held-out results

On the perturbed reference-compliance panel, static routing improved Qwen 1.5B by **8.49 percentage points** over the standalone model. The static gate's advantage over random routing at the same call budget was uncertain. After simulated faults, **Qwen 7B was the only model whose recovery gate outperformed matched random routing on the reference panel with a 95% interval above zero**. The frozen Llama 3B recovery rule sent every episode to the fallback and reduced reference agreement.

The analysis uses 2,852 verified static responses across four models and 2,040 verified post-fault responses across 1,020 matched episodes. The static confirmatory population has 589 perturbed reference cases, including ten request construction failures, and 75 perturbed ToolEyes cases scored for tool-name relevance. There are 579 runnable reference cases. Reference-match rates count construction failures in the denominator. Escalation rates and request times use runnable cases.

## RQ1. Can uncertainty identify tool-call errors?

Higher whole-output mean token negative log-likelihood (NLL) predicts error. Ranking and calibration use responses with available NLL. The probability models were fitted on development data and frozen before held-out evaluation.

| Endpoint | Small model | NLL available | Error prevalence | AUROC | Average precision | AURC | Brier | ECE |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Reference compliance | Qwen 1.5B | 565/589 | 62.7% | 0.714 | 0.811 | 0.448 | 0.207 | 0.067 |
| Reference compliance | Llama 3B | 579/589 | 48.5% | 0.586 | 0.546 | 0.366 | 0.251 | 0.174 |
| Reference compliance | Qwen 7B | 579/589 | 41.8% | 0.696 | 0.604 | 0.249 | 0.228 | 0.077 |
| ToolEyes relevance | Qwen 1.5B | 75/75 | 18.7% | 0.591 | 0.294 | 0.147 | 0.160 | 0.111 |
| ToolEyes relevance | Llama 3B | 75/75 | 20.0% | 0.500 | 0.198 | 0.169 | 0.198 | 0.146 |
| ToolEyes relevance | Qwen 7B | 75/75 | 17.3% | 0.691 | 0.339 | 0.100 | 0.153 | 0.114 |

Qwen 1.5B and Qwen 7B ranked reference errors better than Llama 3B in this sample. Error prevalence gives the no-skill average-precision reference. AURC is the area under the risk–coverage curve over the NLL-eligible cohort, integrating ties as blocks. ECE uses ten equal-width bins. No reference-panel prediction reached the frozen 90% predicted-correctness threshold. On ToolEyes, high-confidence errors were 4/27 for Qwen 1.5B, 3/21 for Llama 3B, and 12/72 for Qwen 7B.

## RQ2. Does static routing improve the accuracy and request-time trade-off?

The fallback is Qwen 14B AWQ. The model-specific gates use the frozen mean-NLL thresholds. The shared gate uses a frozen probability cutoff for each endpoint, applied to development-calibrated probabilities. Both gates automatically refer runnable cases with unusable calls or missing NLL. The 25% development escalation cap was used to select thresholds. The table shows realized held-out referrals.

| Small model | Standalone matches / 589 | Model-specific gate matches / 589 | Referrals / 579 | Gate − standalone, pp [95% CI] | Gate − matched random, pp [95% CI] | Shared gate matches / 589 | Shared referrals / 579 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Qwen 1.5B | 221 | 271 | 145 (25.0%) | +8.49 [+1.73, +14.97] | +0.44 [−1.31, +2.47] | 299 | 282 (48.7%) |
| Llama 3B | 298 | 297 | 166 (28.7%) | −0.17 [−4.79, +3.98] | −1.46 [−4.84, +1.38] | 297 | 181 (31.3%) |
| Qwen 7B | 337 | 334 | 164 (28.3%) | −0.51 [−7.45, +5.53] | −0.65 [−5.92, +3.54] | 339 | 23 (4.0%) |

The fallback alone and always-cascade both matched **329/589** cases. The Qwen 1.5B model-specific gate gained 50 matches over standalone and was 58 matches below fallback alone. The Qwen 7B shared gate gained two matches over standalone, with a paired interval of −0.51 to +1.20 percentage points. All three shared-gate comparisons against matched random had intervals spanning zero. A correctness oracle that could pick the matching response after seeing both outcomes would reach 376, 377 and 389 matches, respectively.

| Small model | Standalone seconds | Model-specific gate seconds | Shared gate seconds | Fallback alone seconds | Always-cascade seconds | Standalone / model-specific gate tokens per match |
|---|---:|---:|---:|---:|---:|---:|
| Qwen 1.5B | 2.05 | 4.50 | 6.67 | 8.53 | 10.58 | 2,464 / 2,584 |
| Llama 3B | 4.42 | 7.28 | 7.62 | 8.53 | 12.96 | 1,938 / 2,546 |
| Qwen 7B | 4.11 | 7.24 | 4.63 | 8.53 | 12.64 | 1,625 / 2,179 |

Times are means over the 579 runnable reference cases. Fallback alone is one request. Both gates and always-cascade include the first request, plus the fallback request whenever it runs. Tokens per match divide all recorded prompt and completion tokens for the policy by its number of reference matches. The Qwen 1.5B model-specific gate used less replayed request time than either fallback baseline and more time and tokens per match than standalone Qwen 1.5B.

| ToolEyes small model | Standalone matches / 75 | Model-specific gate matches / 75 | Model-specific referrals | Shared gate matches / 75 | Shared referrals |
|---|---:|---:|---:|---:|---:|
| Qwen 1.5B | 61 | 63 | 29 | 63 | 35 |
| Llama 3B | 60 | 60 | 23 | 61 | 31 |
| Qwen 7B | 62 | 63 | 18 | 63 | 1 |

Fallback alone and always-cascade each matched 63/75 ToolEyes cases. The 59 previously exposed clean cases are descriptive. Reference and ToolEyes matches were 25/44 and 12/15 for Qwen 1.5B, 31/44 and 12/15 for Llama 3B, 32/44 and 13/15 for Qwen 7B, and 31/44 and 13/15 for Qwen 14B AWQ.

## RQ3. Does the gate improve recovery after simulated faults?

Each policy replay includes the initial and post-fault small-model calls. The gate selectively includes the separately collected fallback response to the same injected feedback. Always-cascade includes the fallback for every episode. The reference endpoint checks agreement with the original clean-anchor benchmark reference.

| Small model | Post-fault small only | Frozen gate | Always-cascade | Gate fallback calls | Gate − small, pp [95% CI] | Gate − matched random, pp [95% CI] |
|---|---:|---:|---:|---:|---:|---:|
| Qwen 1.5B | 19/234 | 88/234 | 88/234 | 187/234 | +29.49 [+21.79, +37.18] | −0.64 [−2.74, +1.03] |
| Llama 3B | 126/258 | 87/258 | 87/258 | 258/258 | −15.12 [−22.48, −8.14] | 0.00 [0.00, 0.00] |
| Qwen 7B | 31/258 | 93/258 | 85/258 | 203/258 | +24.03 [+19.38, +28.29] | +2.91 [+1.08, +5.04] |

Qwen 7B gained eight reference matches and used 55 fewer fallback calls than always-cascade, a gain of 3.10 percentage points [0.78, 5.43]. Qwen 1.5B tied always-cascade in the sample with 47 fewer fallback calls. The Llama 3B gate and always-cascade made identical decisions.

| Small model | Reference seconds, small / gate / always | ToolEyes matches, small / gate / always (out of 90) | ToolEyes gate fallback calls |
|---|---:|---:|---:|
| Qwen 1.5B | 3.77 / 7.82 / 8.62 | 61 / 58 / 43 | 30/90 |
| Llama 3B | 7.15 / 13.15 / 13.15 | 43 / 50 / 50 | 90/90 |
| Qwen 7B | 6.85 / 11.02 / 13.24 | 31 / 40 / 42 | 67/90 |

The 42 candidates with no injected fault were omitted from these denominators. There were 30 for Qwen 1.5B and six each for Llama 3B and Qwen 7B. The complete, verified recovery archive supplies all scored outcomes.

## Interpretation and reproducibility

- The paired, case-weighted 95% intervals use 2,000 percentile bootstrap draws with seed 1729, resampling canonical base groups within benchmark. The matched-random baseline averages ten frozen seeds and matches mandatory referrals and total calls within each model and endpoint. Intervals against random condition on these assignments. Intervals are pointwise.
- The small models used the approved Kaggle T4 FP16 profiles for held-out collection, including two T4s for Qwen 7B. The thresholds remained fixed from development. Static Qwen 14B AWQ evidence spans Colab and Kaggle T4 runs. Differences across collection setups may affect timing and transfer of the calibration.
- Request and episode times sum saved request durations. They exclude live controller and tool-execution latency, GPU billing and utilization. Token counts measure model input and output volume. The agreement metrics measure benchmark reference matches or tool-name relevance. They do not establish live task completion, appropriate abstention after a fault, or monetary savings.
- Repeated sampling remains a development diagnostic. The paired summaries, calibration bins, and full risk–coverage points can be reproduced from the verified scored files with `python -m tools.held_out_evaluation_v1.summarize_results artifacts/held_out_evaluation_v1/scored summary_metrics.json`.
