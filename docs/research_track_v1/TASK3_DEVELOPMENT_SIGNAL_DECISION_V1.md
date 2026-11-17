# Task 3 development signal recommendation v1

Status: development decision record for review. No protocol freeze, fitted final mapping,
routing threshold, or held-out authorization.

## Recommendation

Advance whole-output mean-token negative log-likelihood (NLL) as the primary
single-generation candidate for the Task 4 routing gate. It has substantially
broader score availability than meaningful-token NLL in the corrected primary
development runs, and it adds no extra model generation. This is an operating
cost and coverage choice; it does not assert that mean-token NLL wins on every
benchmark or on the matched all-measure cohort.

Retain Qwen 7B canonical-call entropy as a repeated-sampling challenger.
Canonical disagreement and the exact-string measures remain diagnostic
comparators. Keep the single-sample alternatives in the Task 3 comparisons on
matched eligible rows. The challenger result comes from the development data
used to identify it and needs independent validation. Do not substitute it for
the primary gate based on this result alone.

## Corrected repeated-sampling evidence

There are 30 distinct cases from 15 canonical groups, reused across all three
models, with 10 repeated samples per model and case (900 response slots).
Higher scores rank mismatches of each model’s separately generated single
response. Labels can differ across models on the same case. These are
exploratory diagnostics; repeated samples and variants are dependent.

### Official reference compliance

Common cohort: 24/24 cases across all three models and the measures below.
This cohort does not require meaningful-token eligibility. Values are error AUROC.

| Model | Single mean NLL | Canonical entropy | Canonical disagreement | Exact-string entropy | Exact-string disagreement |
|---|---:|---:|---:|---:|---:|
| Qwen 1.5B | 0.796 | 0.769 | 0.769 | 0.778 | 0.778 |
| Llama 3B | 0.648 | 0.590 | 0.617 | 0.551 | 0.559 |
| Qwen 7B | 0.748 | 0.919 | 0.907 | 0.726 | 0.733 |

| Model | Single responses matched (full panel) | Repeated slots matched (full panel) | Unanimous cases with ten mismatches |
|---|---:|---:|---:|
| Qwen 1.5B | 6/24 | 60/240 | 1 |
| Llama 3B | 8/24 | 53/240 | 1 |
| Qwen 7B | 9/24 | 99/240 | 0 |

### ToolEyes name relevance

Common cohort: 6/6 cases across all three models and the measures below.
This cohort does not require meaningful-token eligibility. Values are error AUROC.

| Model | Single mean NLL | Canonical entropy | Canonical disagreement | Exact-string entropy | Exact-string disagreement |
|---|---:|---:|---:|---:|---:|
| Qwen 1.5B | 1.000 | 1.000 | 1.000 | 0.500 | 0.500 |
| Llama 3B | undefined | undefined | undefined | undefined | undefined |
| Qwen 7B | undefined | undefined | undefined | undefined | undefined |

| Model | Single responses matched (full panel) | Repeated slots matched (full panel) | Unanimous cases with ten mismatches |
|---|---:|---:|---:|
| Qwen 1.5B | 1/6 | 26/60 | 0 |
| Llama 3B | 0/6 | 14/60 | 0 |
| Qwen 7B | 6/6 | 60/60 | 0 |

The ToolEyes name-relevance endpoint stays separate from reference compliance.
AUROC is undefined when all eligible single responses have the same outcome.
A reference match does not establish execution success. Unanimity can coexist
with reference mismatch; an unparsed or no-call cluster is not ten valid calls.

## What still needs to be decided

- Validate the separate sensitivity-only development extension against the
  frozen split. The historical inventory is 35 rows across 34 groups; audit
  corrected construction before treating these as generation denominators.
  Report it separately before combining any sensitivity results.
- On development groups, compare risk at comparable coverage alongside AUROC,
  average precision and missingness. Record benchmark and perturbation results.
  Freeze the candidate rule, tie and missing-score handling, calibration/refit
  policy, and the cost or escalation objective before selecting an operating point.
- Specify where the entropy challenger will be evaluated and how its ten
  generations, plus a separate candidate generation when the policy needs one,
  count toward latency and cost. The present diagnostic used a separate
  single response and did not evaluate an entropy-driven routing policy.
- Complete the shared Task 3/4 review, including fallback, baselines,
  recovery, and final analysis rules. Keep held-out access disabled until
  the separate protocol freeze and controlled evaluation are ready.

## Local evidence fingerprints

These hashes identify the completed development analysis files used to render
this record. Raw prompts, responses, and case identities are omitted here.

| Artifact | SHA-256 |
|---|---|
| `artifacts/local_development_audits/llama3b_corrected_repeated_analysis_v1/summary.json` | `ddfdce1e8b0cf5c733ec30501f7e46d0442e250b0cb16814f06e92a2776dd140` |
| `artifacts/local_development_audits/qwen15b_corrected_repeated_analysis_v1/summary.json` | `b9a290428e939ea03661da03047e7a5c65446379d697d361fa46c923710dd305` |
| `artifacts/local_development_audits/qwen7b_corrected_repeated_analysis_v1/summary.json` | `03529683019cc2cef874067273cd94cf2762dcfa0d5fe819cb1cb4d88fc24bbb` |
| `artifacts/local_development_audits/qwen7b_corrected_repeated_analysis_v1/three_model_comparison.json` | `5b40073c76997cac67b0465a889632ea5b29ae7ff8af62d008fc48656fbd4039` |
