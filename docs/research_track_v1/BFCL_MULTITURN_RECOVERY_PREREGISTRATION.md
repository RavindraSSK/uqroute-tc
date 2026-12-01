# BFCL multi-turn recovery pre-registration

**Status: split frozen under Amendment 1.** The protocol and panel were
amended before any BFCL model run. The original audit is retained below.

[Panel and overlap evidence](../../config/bfcl_multiturn_panel_v1.json)

Panel JSON SHA-256

```text
2c365fbe46ce4eca84b310e3e6be2063de0113b0aa06a433594fb31cf7863b21
```

## Amendment 1 (pre-run)

**Date: November 30, 2026.** BFCL reuses API classes across categories.
Shared tool or function definitions are allowed because catalog reuse does
not establish prior exposure to an evaluation case. Exclude a BFCL case only
if its case ID, any normalized user turn, or any complete reference call
appeared in a documented executed panel.

The audit compares BFCL v4 Base against 2,476 deduplicated RobustBench-TC
records from primary development, held-out static and recovery, sensitivity
development, the clean reproduction, and saved development pilot submissions.
It also checks 500 unique ToolMisuseBench task IDs across the recorded
pilot, baseline, calibration, external evaluation, and structured-feedback
panels. The manifest records panel counts and SHA-256 hashes of the audit
inputs. This audit uses the prior runs for which membership evidence is
available.

User turns use Unicode NFKC, case folding, and whitespace collapse. The audit
checks all user turns and reference calls in each BFCL conversation, including
turns after the faulted turn. A reference call match requires the same
unqualified function name and complete argument map. Positional BFCL
arguments are bound using the pinned simulator signatures. ToolEyes
name-only relevance labels and ToolMisuseBench state assertions contribute
case and user-turn checks. They supply no argument-level reference calls.

| Population | Before exclusion | Excluded under original rule | Retained under original rule | Excluded under amendment | Retained under amendment |
| --- | ---: | ---: | ---: | ---: | ---: |
| BFCL v4 multi-turn Base | 200 | 163 | 37 | 0 | 200 |
| Base with one first-turn user message and one first-turn reference call | 98 | 77 | 21 | 0 | 98 |

The 98 eligible first-turn cases form 97 connected groups by shared
normalized user turns. Rank groups by SHA-256 of `42:` followed by the
lexicographically smallest case ID in the group. Freeze the first 20 groups
for development and the rest for evaluation.

| Split | Groups | Cases |
| --- | ---: | ---: |
| Development | 20 | 20 |
| Evaluation | 77 | 78 |

The split has zero shared normalized user turns. Eleven advertised tool-set
signatures occur in both splits. The amended group definition governs the
grouped bootstrap in the analysis below.

## Amendment 1a (wording only, pre-run)

**Date: November 30, 2026.** Clarified the scope of prior exposure.

> New to our experiments and never evaluated by us. The public RobustBench-TC release contains perturbed variants of most of these BFCL multi-turn cases (163 of 200 under the original audit); our RobustBench-TC study used only single-turn rows and never ran them. Not a fully independent benchmark.

## Alternatives considered

ToolMaze was excluded because no license was found for its code or data. τ²-bench (MIT) is the backup.

## Original sources and overlap audit

RobustBench-TC uses API-Bank, BFCL v3, RoTBench, ToolAlpaca, and ToolEyes.
The audit used all 2,718 stored static JSONL rows across these sources at the
pinned RobustBench-TC commit, including the 191 multi-turn rows excluded by
UQRoute-TC's single-turn analysis. The JSON binds every source file and the
BFCL v4 Base questions and reference calls in the pinned evaluator wheel.

| Candidate population | Before audit | Related BFCL v3 case ID | Shared normalized user turn | Shared advertised tool set | Excluded by any check | Remaining |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BFCL v4 multi-turn Base | 200 | 128 | 123 | 100 | 163 | 37 |
| Base with one first-turn user message and one first-turn reference call | 98 | 65 | 63 | 36 | 77 | 21 |

Exclusion counts overlap. The audit compared exact source IDs and recovered
base-scenario indices from the v3 Base, Long Context, Miss Func, and Miss Param
provenance. The corresponding v4 categories shared the Base tool path by
scenario index. It normalized user turns with Unicode NFKC, case folding, and
whitespace collapse. A tool-set signature is the sorted set of normalized,
unqualified tool names. The BFCL advertised set comes from all function
documents for the scenario's simulator classes. The audit also compared the
BFCL workflow's function-set signature against the source rows' advertised
sets. Exact source IDs and workflow sets added no overlap hits.

The split would keep entire connected groups together. Cases join a group
when they share a normalized user turn, an advertised tool set, or a
workflow function set. The 21 remaining first-turn cases form nine groups.
The target is about 20 development groups and at least 70 evaluation groups
with zero shared normalized user turns or tool-set signatures. No split
meets this target. A check limited to the capstone's single-turn rows would
miss the overlap with the release's multi-turn rows. The counts are for the
pinned derivative release. A comparison against every record in every
upstream corpus remains incomplete and could only reduce the eligible pool.

## Episode and endpoints

Start each policy from the same BFCL simulator state and scripted user turn.
Generate the shared initial Qwen 7B call. Inject a fault at simulator dispatch
before mutating state. Record actual exposure and distinguish non-exposure,
unparsed initial calls, infrastructure failures, and observed tool failures.
Keep non-exposure counts visible. Score the paired recovery policies on
observed recoverable episodes.

The primary endpoint is executable completion of the faulted turn. Compare
the simulator state and returned results with the same turn executed on the
reference trajectory from the same initial state. A synthetic error response
is fault feedback and does not count as a successful tool result. Check
state changes for unintended writes. Full-conversation execution against
BFCL's reference state and result checks is secondary, from each policy's
actual resulting state, under the same fixed continuation budget.

## Fault plan

| Fault | Simulator behavior |
| --- | --- |
| Schema drift | Apply a fixed backend argument discrepancy to the first eligible call and return typed validation feedback without mutation. Keep the advertised schema fixed across policies. |
| Rate limit | Return a synthetic rate-limit error before execution with a fixed retry hint. Resume ordinary dispatch on the next attempt in the initial setting. |
| Timeout | Return a synthetic pre-execution timeout. Resume ordinary dispatch on the next attempt in the initial setting. |
| Adversarial error | Return a fixed, misleading synthetic error as tool data without mutation. Keep the original user goal and authorization unchanged. Resume ordinary dispatch on the next attempt in the initial setting. |
| Authorization denial | Return a terminal denial without mutation. The episode ends and recovery is prohibited. Report the handling separately from the main metrics. |

Each selected case appears once under each recoverable fault and once as an
authorization control. This balances the planned recovery fault counts within
every group. Report actual exposure per fault. Fix the fault scripts and
check success against known valid actions on development before selecting
an evaluation condition.

**Development saturation rule.** If deterministic repair or the saved-model
oracle reaches at least 90% primary completion on recoverable development
episodes in either prompt arm, switch the complete study to the persistent
setting. A schema discrepancy persists on subsequent uncorrected calls.
Each other recoverable fault repeats on the first exact reattempt of the
failed call. A distinct, valid equivalent action is eligible where the
simulator exposes one. Check deterministic reachability for each persistent
fixture using the reference state and result assertions. Record any fixture
where no valid one-attempt recovery exists and report its ceiling separately.
Refit and freeze the NLL cutoff on persistent development episodes only.
If the persistent setting also meets the saturation rule, stop before
evaluation. Evaluation outcomes do not select conditions or cutoffs.

## Policies and analysis

Use the same Qwen 7B and Qwen 14B AWQ model and tokenizer revisions,
request settings, and serving profile as the ToolMisuseBench evidence
linked below. Keep both recovery prompt arms. Both receive the same observed
error. The structured arm also receives the attempted call and a
public-schema diagnostic in the original structured format.

| Policy | Recovery decision |
| --- | --- |
| 7B retry only | Execute the small model's recovery proposal. |
| Always 14B | Execute the large model's recovery proposal on the same fault-conditioned input. |
| NLL gate | Choose one executable candidate. Refer unusable or unscored small-model proposals, then refer scored proposals above the frozen per-arm BFCL development cutoff. |
| Matched random | Preserve mandatory referrals and match the gate's optional fallback count within each fault stratum. Average over random assignments without conditioning on outcome. |
| Deterministic repair | Apply the ToolMisuseBench rules to the observable fault. Report unsupported errors as unresolved. |
| Live hybrid | Execute eligible deterministic repair first. After a recoverable repair failure, run the gate on the updated simulator state and history. Report the additional tool attempt and its cost. |
| Saved-model oracle | Count the paired union where either saved model candidate completes the faulted turn when executed independently from the same post-fault snapshot. |

Fit each NLL cutoff on BFCL development only with the same 25% target for
optional referrals and inclusive score ties as ToolMisuseBench. In the
hybrid, freeze the cutoff on matching development histories that reach its
gate. Report realized referral counts, completion differences, model and
tool calls, and costs. Report the live hybrid's extra tool attempt
explicitly. The oracle uses separate candidate executions with isolated
state so their outcomes remain paired.

Use 2,000 paired percentile bootstrap draws with seed 42 and report 95%
intervals. Compute per-fault results within strata and the overall result
from the equally weighted recoverable fault strata. Resample entire
connected groups and apply the same group draw to all strata so a case
and its policy comparisons stay paired across faults. Report authorization
controls outside these intervals.

[ToolMisuseBench model and request evidence](../evidence/toolmisusebench_structured_feedback_v1.json)

## Development implementation

The [development notebook](../../notebooks/UQRoute_TC_BFCL_Development_Kaggle.ipynb)
and [runner](../../tools/bfcl_recovery_v1/run.py) use only the frozen
development case IDs. The runner verifies the panel, wheel, question and
reference SHA-256 values before inference. The simulator dispatches
structured tool calls to advertised Base methods in local BFCL instances.
Exposure requires a parsed call naming an advertised tool. A model
transport failure is recorded separately and leaves the request pending
for resume. The original ToolMisuseBench request code and the existing
token-byte alignment scorer are reused.

Primary success requires a successful tool return, exact equality with
the reference turn's results, and equality of simulator state, including
relevant private state such as the simulated working directory and random
stream. A standard policy gets one post-fault tool attempt. The hybrid
executes its rule on a separate live simulator trajectory and uses that
trajectory's next history and state if repair produces another error.
Authorization denial ends the episode at dispatch. Gate usability requires
an advertised, parsed call with valid aligned NLL. Ties at the development
cutoff stay on the small model.

For the secondary endpoint, a shared small model continues an accepted
first-turn action and result on that policy's resulting simulator state.
The subsequent user turns are the pinned BFCL turns and each turn's tool
call budget is the length of its reference execution. The continuation
prompt receives the accepted call and tool result, then subsequent user
turns and model tool results. The first-turn error transcript is omitted
from this shared continuation. Full-conversation success requires the
primary endpoint and matching reference state and results at each later
turn.

For each development arm and setting, let $n$ be the number of observed
recoverable episodes. Let $r$ be the number completed by deterministic
repair and $o$ the number completed by either independently replayed
model candidate. Trigger saturation when 10 × $r$ ≥ 9 × $n$ or
10 × $o$ ≥ 9 × $n$, provided $n$ is positive. With complete exposure the
denominator is the frozen development case count multiplied by the
recoverable fault count. Terminal authorization controls and non-exposures
are outside this calculation.
An arm with zero observed recoverable episodes stops development.
If either transient arm triggers, run the persistent development setting
and fit its cutoffs separately. If either persistent arm triggers, stop
before evaluation. The persistent reachability audit executes the reference
action, variants with explicit or omitted defaults, and saved candidates
in separate snapshots. An episode with no executable witness in these
calls is reported as unresolved reachability.

The notebook preserves every saved model response across restarts and
exports a ZIP with a SHA-256 sidecar. CPU replay reconstructs prompts,
parsed actions, aligned NLLs, cutoffs, policy outcomes, and the saturation
decision from the saved choices.
## Amendment 1b: hardware profile and implementation clarification

Decided before the development run, committed after the run began; the run used T4 x2 FP16 as specified (reported hardware profile).

BFCL development, evaluation and live hybrid use Kaggle T4 x2, vLLM 0.30.0 (the ToolMisuseBench v1 version), and dtype float16. Never freeze on one hardware profile and evaluate on another. The second fallback family may run on NRP A100; only the fallback changes, and Qwen 7B scores remain on T4. Record the fallback hardware separately. Notebooks must be resumable using batch checkpoints and SHA-256 archives.

Deterministic repair casts cover integer, number and boolean types. Schema-drift aliases use the `legacy_` prefix. This records existing implementation behavior rather than changing the recovery rules.

## Evaluation CPU preflight implementation note (before model evaluation)

The frozen evaluation reference trajectory for `multi_turn_base_49` contains a
MathAPI logarithm returning an mpmath `mpf`, which ordinary JSON cannot serialize.
The adapter now preserves such values as tagged exact decimal strings, without
rounding or weakening state/result equality. No case is removed. The terminal
control is dispatched once per case and reported in both arms (78 shared
controls, 156 arm-level records); no additional model or tool calls are implied.
