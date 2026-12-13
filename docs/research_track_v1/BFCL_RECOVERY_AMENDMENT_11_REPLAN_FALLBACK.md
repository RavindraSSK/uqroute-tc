# Amendment 11 · A fallback that re-plans the step without the small model's call

**Registered before any Amendment 11 request, including its development check.**
No fallback call made without the small model's history exists. The frozen settings are in
[`config/amendment11_replan_fallback_v1.json`](../../config/amendment11_replan_fallback_v1.json).

## Why

On Pair A (Qwen3-8B → Qwen3-32B-AWQ) the fallback receives the same history as the small model:
the task, the small model's first call and the tool error. In the exploratory first-call split the
32B fallback restored 23 correct first calls that the small model abandoned but fixed only 4 of 76
wrong ones, so even a perfect router would add about 3.5 points over matched random. Amendments 9
and 10 showed the same bound on faults that a re-send cannot pass. Three internal mock reviews of
the paper (draft v12) then raised one confound the design cannot rule out: the fallback may repeat
a wrong first call because it is anchored on the small model's call in its history, not because it
cannot do better. They asked for a fallback that plans the faulted step afresh.

This amendment keeps everything of the Pair A held-out run except what the fallback sees.

## The condition

`replan`: the fallback model (Qwen3-32B-AWQ, Pair A's profile and sampling) receives exactly the
messages of a first call (`first_messages(case)` in `tools/bfcl_recovery_v1/experiment.py`: the
registered system prompt with the tool schemas, and the first user turn). It does **not** see the
small model's first call, the tool error or the small model's retry.

- One `replan` request per case, under the key `transient/replan/<case_id>/fresh/original`. The
  same response is used as the fallback's call in all four transient faults of that case, because
  its input does not depend on the fault.
- No transient fault executes the first call before returning its error (`inject` in
  `tools/bfcl_recovery_v1/simulator.py`), and a transient fault executes any call after its one
  failure. A `replan` call is therefore executed on the case's initial state and scored with the
  registered primary endpoint, exactly as a fallback retry.
- Everything else is copied from the committed Pair A run after checksum verification: the small
  model's first calls, its standard and repair + gate retries, and the frozen Pair A cutoffs
  (`freeze-cutoff-pair-a`, not refitted). No small-model request is sent: the small model's calls
  are read with no server, so a missing one stops the run.
- Policies are the registered ones with the `replan` call in place of the fallback's call: small
  only, always fallback, NLL gate, matched random, rule repair, repair + gate, oracle.

## What changes and what does not

| | Pair A held-out run | This amendment |
| --- | --- | --- |
| Small model, first calls, retries, cases, faults, setting, cutoff, sampling, hardware | Qwen3-8B, transient, 78 held-out, frozen | **same, copied** |
| Fallback model | Qwen3-32B-AWQ | **same** |
| Fallback input | history with the small model's first call and the error | **first-call messages only** |
| Arm | `A.BFCL.original` | **`A11.BFCL.original`** (original error text; small retries unchanged) |
| Endpoint | faulted-turn recovery (primary) | same; no continuation requests |

## Predictions (written before any data)

Episodes are the 312 exposed episodes of `A.BFCL.original` (four transient faults × 78 held-out
cases). All intervals are 2,000-draw paired group bootstraps (seed 42) over the registered group
list, with draws shared between the committed Pair A rows and the Amendment 11 rows.

**H11a (primary, anchoring).** The rescuable share with the `replan` fallback (small retry fails
and the `replan` call succeeds) minus the rescuable share with the history fallback (committed
Pair A rows), over the same 312 episodes: 95% interval above zero. Rationale: if the first-call
bound comes from anchoring on the small model's call, a fallback that plans afresh rescues more of
the failures whose first call was wrong.

**H11b (routing).** Gate − matched random with the `replan` fallback: 95% interval above zero.

**Descriptive, no claims.** Success of every policy with the `replan` fallback; always-fallback
with `replan` minus always-fallback with history; the `replan` call's own success on the case
(the 32B model's first-call success); split by first-call correctness (the committed Pair A repair
outcome under a transient rate limit): wrong first calls the `replan` fallback fixes and correct
ones it restores; capture and perfect-router headroom; per fault.

**Construction checks.** (1) The small model's outcome and the gate's route in every episode equal
the committed Pair A rows. (2) Every `replan` response is one call per case, reused for all four
faults. If (1) fails, the run is reported as invalid.

Reading the outcomes in advance:

| H11a | H11b | Reading |
| --- | --- | --- |
| holds | holds | The first-call bound was partly anchoring; with a re-planning fallback there is headroom, and the gate turns detection into gain |
| holds | fails | Anchoring limited the fallback, but uncertainty does not target the new headroom |
| fails | either | A fallback that plans afresh rescues no more than one that sees the small model's call: the bound is not an anchoring artifact |

## Power, stated in advance

The 312 episodes are 78 cases with four faults each, so the effective sample is about 77 case
groups. Pair A's history fallback rescued 26 of 312. H11a needs the `replan` fallback to rescue
roughly ten or more additional failures to clear zero; a smaller change will be inconclusive.
H11b may be inconclusive whatever H11a shows.

## Order and stop rules

1. Merge this registration and tag it `prereg-amendment-11`.
2. Record the remaining Modal budget in `docs/evidence/amendment11/allocation.json`; run only if it
   covers the projection.
3. **Development check** on the 20 development cases with the committed Pair A development calls.
   It stops the amendment only if the server does not start, a copied small-model call is missing,
   or more than half of the `replan` responses are unparsed. No setting changes because of its
   success rates. Evidence under `docs/evidence/amendment11/dev/`.
4. Commit the registered analysis code, then run the held-out collection, commit its evidence, tag
   `results-amendment-11` and run the registered analysis.
5. The paper reports this amendment whatever its outcome.
