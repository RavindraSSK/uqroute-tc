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
accept none, so the main calibration comparison preserves that decision.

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

Isotonic calibration is a monotonic map of mean token NLL, so it preserves the ranking of cases. A gate on calibrated probability is equivalent to a raw-NLL gate at a different cutoff, apart from ties. The routing differences in this table therefore reflect the selected operating point and tie handling, not a stronger uncertainty signal. Calibration's added value is interpretable probabilities, shown by lower Brier and ECE than the logistic baseline.

For Qwen 1.5B recovery, the isotonic gate made 165 mandatory referrals and one
optional referral, and the small and fallback replies had the same correctness
on every optional case selected by the gate or matched random, producing a zero
difference in every paired bootstrap draw.

For Llama 3B and Qwen 7B static gating, reference matches held steady or
increased. Calibration cut fallback calls with no loss in reference matches,
but no gate beat matched random, indicating escalation before a fault adds
little on this panel. All static intervals against matched random included
zero. Qwen 1.5B static calibration used fewer fallback calls and had two fewer
reference matches.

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

Calibration preserved the Llama recovery gate's 258 referrals. For Qwen 7B,
isotonic recovery reduced fallback calls and retained an advantage over matched
random, with two fewer reference matches. Isotonic ties changed the referral
budgets in both stages, so the frozen and isotonic gates ran at different
operating points.

## Diagnostic — EXPLORATORY, POST-HOC

The Llama 3B mandatory-only diagnostic was selected after the held-out results
had been seen. It applies the rule described in the development review, referring
only replies with unusable calls or missing NLL. The diagnostic matched 128/258
references with 24 referrals. This replay changes the referral rule and does
not measure the effect of isotonic calibration.

The [evidence JSON](../evidence/calibration_baseline_v1.json) records input
hashes, fitted knots, operating points, scores, and the mandatory-only
diagnostic. The CPU replay reproduced the frozen routing counts, matched-random
counts, and paired intervals before comparing the new policies.

## Verification

Replay script and reproduction test: pending. The inputs are the archived response and score files listed by SHA-256 in the evidence JSON.
