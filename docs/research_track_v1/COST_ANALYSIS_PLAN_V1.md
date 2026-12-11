# Cost and latency analysis plan · v1

Written before any held-out output was opened. The Pair A held-out run
finished on Modal (summary written by revision `946df71`, freeze tag
`freeze-cutoff-pair-a` on `ae03125`). Its outputs are on the Modal volume
and have not been downloaded, read or summarized by anyone. Pair B
held-out collection has not started.

This plan is **secondary and descriptive**. It adds no hypothesis test and
changes nothing in the registered primary analysis (gate − matched random,
Amendment 2) or in N1. Everything below uses requests that were already
saved; it sends no new model request.

## Question

How much of the large model's recovery benefit does the gate keep, and at
what fraction of its cost and latency?

## Data

All quantities come from the saved held-out evidence of each pair:

| Quantity | Source |
| --- | --- |
| Wall seconds of each model request | `seconds` in each saved call under `calls/` |
| Prompt and completion tokens | `usage` in each saved call |
| Small-retry and fallback calls, tool attempts, successes per policy | `bfcl-rows.json` (per episode) and `bfcl-summary.json` |
| ToolMisuseBench fallback calls, tool calls, path seconds per policy | `toolmisusebench-records.json`, `toolmisusebench-summary.json` |
| GPU seconds per run, including server starts | `gpu-budget.json`, `run-summary.json` |

All requests ran one at a time on the same Modal A100-80GB profile per
pair, so request seconds are comparable within a pair.

## Policies

Small-only retry, gate, matched random (expected), always-fallback, and the
live hybrid where registered. The saved-model oracle is reported as a
bound only; it is not deployable. Initial requests are shared by every
policy and are excluded from the recovery cost. They are reported
separately.

## Metrics

Each metric is computed per arm, per pair and fault-macro averaged in the
same way as the registered success rates.

1. **Recovery model cost.** For each policy, the sum of measured request
   seconds of the recovery calls it actually uses: the small retry, plus
   the fallback call where the policy refers. Matched random uses its
   expected cost under the registered referral probabilities. Reported in
   A100-seconds and in dollars.
2. **Fallback rate.** Fallback calls divided by exposed recoverable episodes.
3. **Relative cost.** Gate recovery cost ÷ always-fallback recovery cost, on
   the same episodes.
4. **Gain retention.** (gate success − small-only success) ÷ (always-fallback
   success − small-only success), using the registered primary endpoint.
   It is reported only where the denominator's 95% interval lies wholly
   above zero; otherwise it is reported as not defined.
5. **Incremental cost per extra success** relative to small-only: Δ recovery
   cost ÷ Δ successes, for the gate and for always-fallback.
6. **Latency.** Mean measured recovery path seconds per episode (calls are
   sequential), and for ToolMisuseBench the frozen study's
   `mean_measured_component_path_seconds`.

Intervals for metrics 1–5 use the registered paired group bootstrap
(2,000 draws, seed 42, whole connected groups, shared draws across faults
and policies). Ratios are computed inside each draw.

## Dollar conversion

**Primary:** measured A100-seconds × the Modal A100-80GB container rate used
for every budget decision in this study: $3.39 per hour (GPU plus 8 CPU and
64 GiB, per `tools/modal_runner/README.md`, December 2026). The rate is a
constant multiplier, so it changes no ratio.

**Sensitivity (token-based):** prompt and completion tokens × a public
per-token price list for the same or nearest model sizes. The price table is
fetched once from a single named provider page, committed as JSON with its
URL and date, and fixed before the token analysis runs. If no provider lists
comparable models, this sensitivity is omitted and the omission is reported.

## Budget curve (descriptive)

For referral fractions 5, 10, 15, 20, 25, 30, 40 and 50%: fit the cutoff on
**development only** with the registered rule at that fraction, apply it to
the saved held-out responses offline, and report success, fallback rate and
recovery cost. The registered 25% point is the only preregistered operating
point; the others are descriptive and are not selected after looking. This
needs no new request because small and fallback responses were saved for
every eligible retry.

## Reporting

- One table per pair: policy × {success, fallback rate, recovery cost
  (A100-s and $), latency}, with intervals.
- One headline sentence per pair in this form, with intervals: "the gate
  keeps X% of always-fallback's gain at Y% of its recovery cost."
- One budget-curve figure covering all benchmarks.
- Every number is reproducible by a CPU script from the committed evidence.
  The script and its outputs are committed with SHA-256 sidecars.

## Record

Written after the Pair A held-out run completed on Modal and before any of
its outputs were downloaded or read; before Pair B held-out collection.
