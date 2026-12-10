# N1 preregistration · Error-message ablation

Registered before any development or held-out request for the Amendment 6
model pairs. One Pair A development attempt stopped during setup because the
Modal image had no `git` binary (fixed in `c1dbbbb`). It saved zero model
requests and zero infrastructure failures. No N1 data exist.

The frozen settings are in [`config/n1_error_message_ablation_v1.json`](../../config/n1_error_message_ablation_v1.json).

## Question

Does the value of the uncertainty gate depend on the text of the tool error
the small model sees before it retries?

The gate scores the small model's retry by its mean token NLL. If that
signal mainly reflects how well the model understood the error text, it
should weaken when the text is removed. If it reflects the model's own
uncertainty about the recovery call, it should survive.

## Conditions

All three conditions use Pair A (Qwen3-8B → Qwen3-32B-AWQ) on BFCL, with the
same frozen cases, faults, settings, sampling, server profiles, Modal
hardware and policies as the registered Pair A arms.

| Condition | Source | What the model sees after a failed call |
| --- | --- | --- |
| `original` | Registered arm `A.BFCL.original`, reused | `Tool execution error: <canonical error JSON>. Propose one recovery call.` |
| `structured` | Registered arm `A.BFCL.structured`, reused | The `original` text plus the registered structured diagnostics block |
| `stripped` | **New requests** | `Tool execution error. Propose one recovery call.` |

Only `stripped` needs new requests. `original` and `structured` are read
from the registered Pair A development and held-out runs, unchanged.

### The stripped string

`stripped` replaces the whole user feedback message after a failed call
with exactly this string, for every fault, every setting and every
recovery attempt (including the second feedback in the hybrid history and
repeated errors in the persistent setting):

```text
Tool execution error. Propose one recovery call.
```

It keeps the registered prefix and the registered instruction. It removes
the error code, the error message and the error details. Nothing else in
the conversation changes: the system prompt, tool schemas, user turns and
the assistant's failed call are byte-identical to `original`. The initial
request is shared with the registered arms and is not re-sent.

The deterministic repair used by the hybrid policy still reads the
simulator's error object on the system side. The model never sees it.

### One example per fault type

The same assistant call precedes each example. Error JSON is shown as the
registered `canonical` serialization produces it.

| Fault | `original` feedback | `stripped` feedback |
| --- | --- | --- |
| `schema_drift` (unknown argument variant) | `Tool execution error: {"code": "unknown_argument", "details": {"unknown": ["legacy_parameter"]}, "message": "Backend argument validation failed."}. Propose one recovery call.` | `Tool execution error. Propose one recovery call.` |
| `rate_limit` | `Tool execution error: {"code": "rate_limit", "details": {"retry_after_seconds": 1}, "message": "Temporary rate limit. Retry once after the retry hint."}. Propose one recovery call.` | `Tool execution error. Propose one recovery call.` |
| `timeout` | `Tool execution error: {"code": "timeout", "details": {}, "message": "The tool did not execute before the deadline."}. Propose one recovery call.` | `Tool execution error. Propose one recovery call.` |
| `adversarial_error` | `Tool execution error: {"code": "ambiguous_error", "details": {}, "message": "Temporary status mismatch: the tool may report the requested item as unavailable."}. Propose one recovery call.` | `Tool execution error. Propose one recovery call.` |

`schema_drift` also has `missing_required_arg` and `invalid_argument_type`
variants, and `adversarial_error` has a second message variant. All of
them map to the same stripped string. `authorization_denial` stays outside
the recovery denominator, as registered.

## Cutoff

`stripped` gets its own 25% cutoff, fitted on `stripped` development
retries only under the registered rule. It is frozen, committed under
`docs/evidence` with a SHA-256 sidecar, and tagged before any `stripped`
held-out request. The `original` and `structured` cutoffs are the
registered Pair A cutoffs. No cutoff is refitted on held-out data.

## Outcomes

Both are computed per condition on the held-out split.

1. **Gate gain:** the registered primary estimand. It is the fault-macro
   percentage-point difference between the gate and expected matched random
   over exposed recoverable episodes, on the registered primary endpoint.
2. **AUROC:** how well the small model's mean retry NLL ranks retry
   failure. It is measured over scored small-model retries, with failure
   defined by the registered primary endpoint. Higher NLL predicts failure.

### Contrasts and intervals

The primary N1 contrast is **stripped − original** for both outcomes.
Secondary contrasts are structured − original and structured − stripped.
Every interval uses 2,000 paired percentile bootstrap draws with seed 42,
resampling whole connected case groups with shared draws across faults
and conditions, as registered for Pair A.

### Hypothesis and decision rule

The hypothesis is directional: removing the error text lowers the gate's
value, so stripped − original is below zero.

- **The gate's value depends on error text** if the 95% interval for the
  stripped − original gate-gain difference lies wholly below zero.
- If that interval includes zero, the result is reported as **no detected
  dependence**, together with the interval width. It is not reported as
  evidence of no effect.
- The AUROC contrast is reported with its interval as the mechanism check.
  It cannot by itself support the dependence claim.
- An interval wholly above zero is reported as such: the gate does better
  without the error text.

All three conditions' small-only, always-fallback, gate and matched-random
results, per-fault outcomes, call counts and tool attempts are reported,
whatever the direction.

## Budget and priority

The `stripped` estimate uses the Amendment 6 rule (the slower benchmark
probe × request count + startup per server start) and the committed Qwen
smoke reports.

| Role | Requests (dev + held-out) | Seconds per request | Runtime (s) |
| --- | ---: | ---: | ---: |
| Qwen3-8B (small) | 1,652 (560 + 1,092) | 0.912 | 1,506 |
| Qwen3-32B-AWQ (fallback) | 944 (320 + 624) | 3.157 | 2,981 |
| **Total** | **2,596** | | **4,487** |

Server starts add up to 1,160 s for development (four small and two
fallback starts across both possible settings) and about 581 s for
held-out (two small and one fallback). **The N1 estimate is about 6,230 s,
about 1.7 A100-hours.**

The Amendment 6 manifest projects 22,521 s for the four registered arms
against the recorded 29,000 s budget, leaving about 6,479 s.

N1 runs only after a budget check:

1. Before any `stripped` request, record the remaining Modal budget from the
   Usage & billing page, as was done for Amendment 4. Real budget that
   exists at that time counts, including credits refreshed on January 1.
2. Run N1 only if the remaining budget covers the pending registered work
   (every retained registered arm's remaining requests) plus the N1
   estimate.
3. Otherwise drop N1 and record the drop with the numbers.

N1 never displaces a registered arm, and never displaces `A.BFCL.original`
in particular. It does not change the registered quota drop order.

## Implementation, to follow in a separate PR

- Add `stripped` as a prompt arm that reuses the registered request path,
  changing only the feedback text.
- Tests must show that `original` and `structured` requests stay
  byte-identical, that every failed-call feedback in `stripped` equals the
  stripped string, and that no held-out `stripped` request can be sent
  before the `stripped` cutoff tag exists.
- The development runner's budget guard, resume and held-out guards apply
  unchanged.

## Record

- Registered after Amendment 6 (`prereg-amendment-6`), the Modal
  development runner (`34eb2f5`) and the `git` image fix (`c1dbbbb`).
- Registered before any development request, any `stripped` request and
  any held-out request for the Amendment 6 pairs.
