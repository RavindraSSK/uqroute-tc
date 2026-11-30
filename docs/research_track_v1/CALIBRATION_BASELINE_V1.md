# Post-hoc isotonic calibration baseline

This CPU analysis uses frozen RobustBench-TC data. It measures agreement
with the released references for perturbed static cases and injected recovery
episodes. ToolEyes has a separate endpoint.

The isotonic fit maps mean token NLL to the probability of reference error.
The map increases monotonically and clips predictions outside the development
score range. All fits used primary development groups only. The static
referral cap remains 25% of development cases. The Qwen recovery cap remains
75% of development episodes. The inclusive thresholds keep score ties
together. Mandatory referrals and cohort exclusions follow the
[held-out protocol](../config/held_out_protocol_v1.json).

The frozen Llama recovery cutoff is null. The runtime interprets null as
accept none, so the main calibration comparison preserves that decision. A
separate mandatory-only diagnostic evaluates the rule described in the
development review. The diagnostic refers unusable replies and replies
without NLL.

## Routing on held-out groups

Each gate has its own matched-random comparator at the realized fallback
budget. The comparator preserves mandatory referrals. Intervals use
2,000 paired case-weighted bootstrap draws with seed 1729, resampling
canonical groups within benchmark. Values in brackets are 95% intervals
in percentage points.

| Stage | Small model | Frozen matches | Isotonic matches | Frozen calls | Isotonic calls | Frozen vs random, pp | Isotonic vs random, pp |
| --- | --- | ---: | ---: | ---: | ---: | --- | --- |
| Static | Qwen 1.5B | 271/589 | 269/589 | 145 | 120 | +0.44 [−1.31, +2.47] | +0.51 [−0.49, +1.65] |
| Static | Llama 3B | 297/589 | 297/589 | 166 | 18 | −1.46 [−4.84, +1.38] | −0.24 [−0.57, +0.02] |
| Static | Qwen 7B | 334/589 | 337/589 | 164 | 53 | −0.65 [−5.92, +3.54] | −0.24 [−1.76, +1.20] |
| Recovery | Qwen 1.5B | 88/234 | 90/234 | 187 | 166 | −0.64 [−2.74, +1.03] | 0.00 [0.00, 0.00] |
| Recovery | Llama 3B | 87/258 | 87/258 | 258 | 258 | 0.00 [0.00, 0.00] | 0.00 [0.00, 0.00] |
| Recovery | Qwen 7B | 93/258 | 91/258 | 203 | 183 | +2.91 [+1.08, +5.04] | +2.05 [+0.62, +3.72] |

## Error probability calibration

Brier score and expected calibration error (ECE) use only rows with NLL.
ECE uses 10 equal-width bins. Raw NLL has no probability metrics. The existing
static ridge-logistic measurements give a probability baseline on the same
rows. A corresponding frozen recovery probability baseline is not recorded.

| Stage | Small model | Rows with NLL | Original logistic Brier | Isotonic Brier | Original logistic ECE | Isotonic ECE |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Static | Qwen 1.5B | 565 | 0.207 | 0.201 | 0.067 | 0.046 |
| Static | Llama 3B | 579 | 0.251 | 0.232 | 0.174 | 0.110 |
| Static | Qwen 7B | 579 | 0.228 | 0.213 | 0.077 | 0.064 |
| Recovery | Qwen 1.5B | 234 | not recorded | 0.076 | not recorded | 0.041 |
| Recovery | Llama 3B | 258 | not recorded | 0.223 | not recorded | 0.099 |
| Recovery | Qwen 7B | 258 | not recorded | 0.086 | not recorded | 0.044 |

Calibration preserved the Llama recovery gate's 258 referrals. The separate
mandatory-only diagnostic matched 128/258 references with 24 referrals.
Changing the null-cutoff handling would change the policy. The isotonic fit
alone leaves that behavior intact. For Qwen 7B, isotonic recovery reduced
fallback calls and retained an advantage over matched random, with two fewer
reference matches. Isotonic ties changed the referral budgets in both stages,
so the frozen and isotonic gates ran at different operating points.

The [evidence JSON](../evidence/calibration_baseline_v1.json) records input
hashes, fitted knots, operating points, scores, and the mandatory-only
diagnostic. The CPU replay reproduced the frozen routing counts, matched-random
counts, and paired intervals before comparing the new policies.
