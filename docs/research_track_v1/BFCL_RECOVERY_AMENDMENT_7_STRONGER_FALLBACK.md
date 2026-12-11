# Amendment 7 · A stronger fallback for Pair A

**Registered before any Amendment 7 request, including its smoke.** No
Qwen2.5-72B response exists. The frozen settings are in
[`config/amendment7_stronger_fallback_v1.json`](../../config/amendment7_stronger_fallback_v1.json).

## Why

The held-out results showed a small gate advantage over matched random
referral (Pair A original: +0.94 pp [−0.42, +2.31]). An exploratory analysis
written after those results (`tools/analysis_v1/fault_breakdown.py`) explained
it by **headroom**: of 98 failed small retries, the Qwen3-32B fallback fixed
only 26, none of them on rate limits or timeouts, where the first call itself
was already wrong. That explanation was found on the same held-out cases, so it
needs a test with data it has not seen.

This amendment changes only the fallback model and states, before any data,
what the explanation predicts.

## What changes and what does not

| | Pair A (registered) | Pair C (this amendment) |
| --- | --- | --- |
| Small model | Qwen3-8B FP16 | **same**: every request whose model and messages match a saved Pair A held-out request is copied from that run after its checksum is verified |
| Fallback | Qwen3-32B-AWQ | **Qwen/Qwen2.5-72B-Instruct-AWQ**, revision `698703eae6604af048a3d2f509995dc302088217`, float16 activations |
| Cases | 78 held-out BFCL cases, 120 ToolMisuseBench tasks | same |
| Faults, setting | four recoverable faults, transient (frozen) | same |
| Cutoffs | frozen at `freeze-cutoff-pair-a` | **same values, not refitted**: the gate scores only the small retry, which is unchanged |
| Prompts, sampling, context | registered | same (temperature 0.01, top-p 0.8, top-k 20, repetition penalty 1.05, seed 42, 256 tokens, 8,192 context) |
| Hardware, engine | one Modal A100-80GB, vLLM 0.30.0, pinned image | same |
| Policies, scoring | registered | same, including matched random, repair and repair + gate |

There is no development run: the cutoff depends only on the small model's
retries, and those are identical to Pair A's. Because gate decisions and
matched-random probabilities are identical in both pairs, every C − A
difference comes from the fallback's calls alone.

Arms: `C.BFCL.original` (primary for this amendment), `C.BFCL.structured` and
`C.ToolMisuseBench.original` (secondary). The code reuses the Pair A arm
names internally and labels the run pair `C`.

### Why this model

It is the largest open instruction model that fits one A100-80GB under the
registered serving profile, follows the registered JSON-only output format,
and needs no gated access. It is not known in advance to be better than
Qwen3-32B at multi-turn tool use; the manipulation check below measures that
instead of assuming it.

A fresh BFCL panel was also considered and dropped: the 98 frozen cases are
all of the eligible multi-turn base cases (`config/bfcl_multiturn_panel_v1.json`,
`available_eligible_cases`), and every other case overlaps an executed project
panel under Amendment 1's exclusion rule.

## Predictions (written before any data)

All tests use the registered primary endpoint, fault-macro rates over exposed
episodes, and 2,000 paired group-bootstrap draws (seed 42) over the same group
list as the registered intervals, with draws shared across faults, policies
and pairs.

**H7c (primary mechanism prediction).** On `C.BFCL.original`, the number of
episodes in which the small retry fails and the 72B fallback succeeds is
**at most 2 on rate_limit and at most 2 on timeout**. Rationale: in the
transient setting these faults clear on retry, so a failed recovery there means
the shared first call was wrong, and no fallback sees a different first call.
More than 2 on either fault falsifies this part of the explanation.

**H7a (headroom).** The rescuable share (small fails and fallback succeeds),
C minus A on BFCL original, has a 95% interval above zero.

**H7b (gain follows headroom).** (gate − matched random) on C minus the same
on A, BFCL original, has a 95% interval above zero. We also report gate −
matched random on `C.BFCL.original` alone, supported if its interval lies above
zero.

**Manipulation check (descriptive).** Always-fallback success, C minus A, BFCL
original, with its interval. If it is not positive, H7a and H7b are reported
but read as "the larger model is not a stronger fallback here", not as a test
of the explanation.

Reading the outcomes in advance:

| H7c | H7a | H7b | Reading |
| --- | --- | --- | --- |
| holds | holds | holds | Headroom limits the gate, and more headroom turns into gain |
| holds | holds | fails | More headroom, but the gate does not target it: signal, not headroom, is the limit |
| holds | fails | — | A larger fallback does not rescue more; the failures are unrecoverable at the recovery step |
| fails | — | — | The first-call explanation for transient faults is wrong |

Secondary arms are reported with the same quantities and no claims. Secondary
endpoint (full conversation) and measured recovery seconds are reported
descriptively.

## Order and stop rules

1. Merge this registration and tag it `prereg-amendment-7`.
2. Download the pinned 72B weights on CPU and run the registered smoke
   (`--step smoke --model qwen72b`). If any probe fails, Amendment 7 stops; no
   serving setting is changed to make it pass.
3. Commit the smoke report under `docs/evidence/amendment7/smoke/` and record
   the remaining Modal budget in `docs/evidence/amendment7/allocation.json`.
   The held-out run proceeds only if the remaining seconds cover the v6
   projection for both roles.
4. Run `--step c-eval`. It checks the tag, the committed smoke and allocation,
   that the Pair A run on the volume is the committed one, and the budget,
   before allocating a GPU.
5. Commit the held-out evidence and tag `results-amendment-7`; then run the
   registered analysis.
