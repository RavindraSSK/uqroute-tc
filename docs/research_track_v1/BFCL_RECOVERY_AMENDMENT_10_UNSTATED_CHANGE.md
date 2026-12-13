# Amendment 10 · An interface change whose repair the error does not state

**Registered before any Amendment 10 request, including its development check.**
No response to an `interface_change_unstated` episode exists. The frozen settings are in
[`config/amendment10_unstated_change_v1.json`](../../config/amendment10_unstated_change_v1.json).

## Why

Amendment 9 (tag `prereg-amendment-9`, results tag `results-amendment-9`) added a fault that a
re-send cannot pass: the backend renamed one argument to `<name>_v2` and the error named the
rejected argument and carried the updated schema. Both models made that rename in all 69
held-out episodes and copied the rest of the first call, so recovery equalled first-call
correctness and the fallback rescued none of the failures (H9a and H9b not supported). Internal
mock reviews of the paper then named one remaining gap: the error stated the fix, so the study
still did not test repairs that the error leaves unstated.

This amendment keeps everything of Amendment 9 except what the error reveals.

## The fault

`interface_change_unstated` (`tools/bfcl_recovery_v1/simulator.py`, `UNSTATED`):

- One argument of the first call, chosen by the same registered digest as Amendment 9, is
  renamed in the backend for the rest of the episode to an **opaque** name,
  `arg_<first 6 hex digits of SHA-256("<tool>:<argument>")>`, which does not contain the old name.
- The error returned to the model is
  `{"code": "interface_changed", "message": "Backend argument validation failed: this tool's interface has changed. See the updated schema.", "details": {"tool": …, "updated_schema": …}}`.
  It does **not** name the rejected argument. The updated schema keeps every argument's type and
  description; only the renamed argument's key changes.
- As in Amendment 9, any call to that tool that still carries the old argument fails every time;
  a call with the new name is translated back and executed; other tools are unaffected; a first
  call with no arguments cannot be exposed.
- Rule repair uses only visible information: the argument of the call that the updated schema no
  longer lists, renamed to the single property that the updated schema adds. It makes no model call.

Checked on Pair A's committed held-out first calls before registration (no model call, no
response to this fault seen): 69 of 78 cases are exposed; the schema diff is exactly one argument
in all 69; no new name collides with an existing argument; an exact re-send fails in all 69. The
old argument name occurs as an ordinary word in some description (for example `name` in "Name of
the company") in 36 of the 69 errors; no error names the rejected argument or the mapping.

Unit tests in `tests/unit/test_bfcl_recovery_v1.py` check that the error omits the argument, that
the new name hides the old one, that every re-send fails, that the renamed call executes, and that
repair diffs only the visible schemas.

## What changes and what does not

| | Amendment 9 | This amendment |
| --- | --- | --- |
| Models, first calls, cases, cutoff, prompts, sampling, hardware | Pair A, copied, 78 held-out, frozen Pair A cutoff | **same** |
| Fault | `interface_change`: `<name>_v2`, error names the argument | **`interface_change_unstated`**: opaque name, error does not name it |
| Arm | `A9.BFCL.original` | **`A10.BFCL.original`** (original error-text arm) |
| Policies | small, always fallback, gate, matched random, rule repair, repair + gate, oracle | same |
| Endpoint | faulted-turn recovery only | same |

## Predictions (written before any data)

All intervals are 2,000-draw paired group bootstraps (seed 42) over the registered group list,
with draws shared with the committed Amendment 9 held-out rows.

**H10a (primary, headroom).** The rescuable share (small retry fails and the fallback's retry
succeeds) on `interface_change_unstated` minus the rescuable share on Amendment 9's
`interface_change`, over the same exposed cases: 95% interval above zero. Rationale: when the
error does not state the fix, the repair needs inference from the schema, which a larger model may
do where the small model does not.

**H10b (routing).** Gate − matched random on `interface_change_unstated`: 95% interval above zero.

**Descriptive, no claims.** Success of every policy; AUROC of mean retry NLL for small-retry
failure; capture; all split by first-call correctness (the committed Pair A repair outcome under a
transient rate limit); for each model's retry, whether it uses the new name, drops the old one and
keeps the rest of the first call.

**Construction check.** An exact re-send of the first call fails in every exposed episode. If it
does not, the run is reported as invalid.

Reading the outcomes in advance:

| H10a | H10b | Reading |
| --- | --- | --- |
| holds | holds | When the repair is unstated, the larger model rescues failures the small model cannot, and the gate turns detection into gain |
| holds | fails | Headroom appears, but uncertainty does not target it |
| fails | either | Even when the repair must be inferred, the fallback rescues no more than when it is named: recovery stays bounded by the small model's own first call |

## Power, stated in advance

At most 69 episodes in one fault. Amendment 9's rescuable share was zero, so H10a needs only a few
rescues to hold; H10b may be inconclusive.

## Order and stop rules

As in Amendment 9:

1. Merge this registration and tag it `prereg-amendment-10`.
2. **Development check** on the 20 development cases. It stops the amendment only if a server
   does not start or more than half of small or fallback retries are unparsed. No setting changes
   because of its success rates. Evidence under `docs/evidence/amendment10/dev/`.
3. Record the remaining Modal budget in `docs/evidence/amendment10/allocation.json`; run only if it
   covers the projection.
4. Run the held-out collection, commit its evidence, tag `results-amendment-10`, then run the
   registered analysis, whose code is committed before the held-out evidence.
5. The paper reports this amendment whatever its outcome.
