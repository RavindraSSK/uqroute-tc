# Amendment 9 · A fault that a re-send cannot pass

**Registered before any Amendment 9 request, including its development check.**
No response to an `interface_change` episode exists. The frozen settings are in
[`config/amendment9_changed_call_v1.json`](../../config/amendment9_changed_call_v1.json).

## Why

Every registered fault clears on a retry. Rate limits and timeouts pass on the
second attempt, the adversarial message changes nothing, and the schema-drift
error names a change that the simulator, not the model, made to the call. So a
re-send of a correct first call always recovers, and recovery is bounded by the
first call's correctness (`tools/analysis_v1/first_call.py`, exploratory:
on Pair A the fallback restored 23 abandoned correct calls and fixed 4 of 76
wrong ones). Three independent mock reviews of the paper named this as its main
weakness: the finding that detection is not rescue may be a property of
spurious faults.

This amendment adds one fault in which the backend really changes and a
re-send fails, and states before any data what each reading predicts.

## The fault

`interface_change` (`tools/bfcl_recovery_v1/simulator.py`, `CHANGED`):

- One argument of the first call, chosen by the registered digest of case ID,
  fault and seed, is renamed in the backend to `<name>_v2` for the rest of the
  episode. The tool schema in the system prompt is unchanged.
- The error returned to the model is
  `{"code": "interface_changed", "message": "Backend argument validation failed: this tool's interface has changed.", "details": {"tool": …, "rejected_argument": …, "updated_schema": …}}`,
  with the tool's full updated schema.
- Any call to that tool that still carries the old argument fails, every time.
  A call that uses the new name is translated back and executed. Other tools
  are unaffected.
- A first call with no arguments cannot be exposed. On Pair A's saved held-out
  first calls, 69 of 78 cases have one (counted from the committed rows before
  registration; no response to this fault was seen).
- Rule repair renames the rejected argument to the single property that the
  updated schema adds, using only the prompt's schema and the error. It makes
  no model call.

Unit tests in `tests/unit/test_bfcl_recovery_v1.py` check that every re-send
fails, that the renamed call executes, that the prompt's schema is untouched,
and that repair uses only visible schemas.

## What changes and what does not

| | Pair A (registered) | This amendment |
| --- | --- | --- |
| Models | Qwen3-8B FP16 → Qwen3-32B-AWQ | **same** |
| First calls | saved held-out run | **copied** from it after checksum verification |
| Cases | 78 held-out BFCL cases | same 78; exposed when the first call has an argument |
| Faults | four recoverable, transient | **`interface_change` only** |
| Arm | `A.BFCL.original` | **`A9.BFCL.original`**: original error text only |
| Cutoffs | frozen at `freeze-cutoff-pair-a` | **same values, not refitted** |
| Prompts, sampling, context, hardware | registered | same |
| Policies | small, always fallback, gate, matched random, rule repair, repair + gate, oracle | same |
| Endpoint | faulted-turn recovery; full conversation secondary | **faulted-turn recovery only** |

The cutoff is not refitted because the gate is the registered gate: the
question is whether it works on a fault it was not tuned on. Matched random
refers the gate's share of optional retries on this fault, at random.

## Predictions (written before any data)

All intervals are 2,000-draw paired group bootstraps (seed 42) over the
registered group list, with draws shared with the committed Pair A rows.

**H9a (primary, headroom).** The rescuable share (small retry fails and the
fallback's retry succeeds) on `interface_change` minus the fault-macro
rescuable share on `A.BFCL.original`: 95% interval above zero. Rationale: a
re-send cannot pass, so success needs a changed call, which a stronger model
reading the updated schema may produce where the small model does not.

**H9b (routing).** Gate − matched random on `interface_change`: 95% interval
above zero.

**Descriptive, no claims.** Success of every policy; AUROC of mean retry NLL
for small-retry failure; capture (gate − matched random) / (oracle − matched
random); all of these split by first-call correctness, labelled by the
committed Pair A repair outcome under transient rate limits (a lone re-send).

**Construction check.** An exact re-send of the first call fails in every
exposed episode. If it does not, the run is reported as invalid.

Reading the outcomes in advance:

| H9a | H9b | Reading |
| --- | --- | --- |
| holds | holds | When recovery needs a changed call, headroom appears and the gate turns it into gain: the paper's main finding is limited to spurious faults |
| holds | fails | Headroom appears but uncertainty does not target it: signal, not headroom, limits the gate on this fault |
| fails | either | Even when a re-send cannot pass, the fallback rescues little more: detection is not rescue beyond spurious faults |

## Power, stated in advance

One fault on at most 69 cases. The minimum detectable gate − matched random
difference will be several points; H9b may be inconclusive. H9a compares
rescuable shares, which differ more between faults on Pair A, and is primary
for that reason.

## Order and stop rules

1. Merge this registration and tag it `prereg-amendment-9`.
2. **Development check** on the 20 development cases with the same fault and
   models. It stops the amendment only if the pipeline fails: a server does not
   start, or more than half of small or fallback retries are unparsed. No
   setting, prompt or cutoff is changed because of its success rates. Its
   evidence is committed under `docs/evidence/amendment9/dev/`.
3. Record the remaining Modal budget in `docs/evidence/amendment9/allocation.json`.
   The held-out run proceeds only if it covers the projection from the
   committed Amendment 4 smokes for both roles.
4. Run the held-out collection. Commit its evidence and tag
   `results-amendment-9`; then run the registered analysis.
5. The paper reports this amendment whatever its outcome.
