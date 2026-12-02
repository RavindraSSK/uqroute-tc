---
bibliography: ../references.bib
---

# UQRoute-TC — Uncertainty-Gated Routing and Recovery for Reliable Tool Calling

Ravindra Siva Sai Kumar Medicharla · M.S. in Artificial Intelligence · Saint Louis University

## Abstract

Tool-using language models must decide how to recover after a tool call fails.
Escalating every failure to a larger model increases model use. Selective
escalation is useful only if the gate identifies cases where the larger model
helps. UQRoute-TC tests uncertainty gating at the post-fault recovery moment
against matched-random escalation on three benchmarks, two with executable
completion. The gate scores a small-model retry using mean token negative
log-likelihood and applies a development-frozen cutoff. On RobustBench-TC,
ToolMisuseBench, and the original BFCL prompt, the gate gained 2.91, 2.36,
and 2.75 percentage points over matched random, respectively, with paired
95% confidence intervals above zero. The structured BFCL interval included
zero. The gate made fewer fallback calls than always-fallback on all three
reported panels. The success interval was above zero on RobustBench-TC,
included zero on BFCL, and was unavailable on ToolMisuseBench. Deterministic
repair remained competitive, and the BFCL hybrid improved completion with
an additional attempt opportunity. Static gates showed no clear advantage
over matched random. These results support post-fault case selection under
a fixed fallback budget while identifying where simpler recovery remains competitive.

## 1 Introduction

Tool-calling agents use language-model outputs to choose functions and fill
their arguments. A plausible call can still fail when an API changes its
schema, times out, or returns an error the agent must interpret. After that
failure the agent has both the attempted call and the fault response. This
creates a decision distinct from choosing a model for the initial request.
The system can ask a smaller model for a retry and decide whether that
particular proposal warrants escalation.

The contribution is **uncertainty gating at the post-fault recovery moment in
tool calling, tested against matched-random escalation on three benchmarks,
two with executable completion**. Matched random preserves the gate's budget
and mandatory referrals. Comparing at a fixed budget tests whether
uncertainty helps select which cases should receive the larger model.
The experiments use frozen models and development-selected operating points.

The held-out findings were:

- The Qwen recovery gate on RobustBench-TC and the original-prompt gates
  on ToolMisuseBench and BFCL beat matched random with paired intervals
  above zero. The structured BFCL interval included zero.

- The gate used fewer fallback calls than always-fallback on each reported
  panel. A paired interval above zero supported the success contrast on
  RobustBench-TC.
- Deterministic repair tied the ToolMisuseBench gate and was close to the
  BFCL gate. The BFCL repair-first hybrid improved faulted-turn completion
  over the gate with a larger attempt budget.
- Structured feedback reduced small-model retry success on both executable
  benchmarks. The static gates offered no clear gain over matched random.

## Research questions from the proposal

The proposal asks whether uncertainty continues to discriminate under
deployment perturbations, whether it improves pre-execution routing, and
whether it helps recover after a tool fault. The following answers use the
frozen held-out runs and distinguish predictive discrimination, the value
of case selection, and the resources used for that selection.

### RQ1. Do uncertainty signals survive deployment perturbations?

Yes. Mean token NLL retained error-ranking signal on the perturbed
reference panel. The table gives held-out, error-positive AUROC. The
reference panel scores agreement with benchmark references. ToolEyes
scores tool-name relevance separately.

| Small model | Perturbed reference-panel AUROC | Perturbed ToolEyes AUROC |
| --- | ---: | ---: |
| Qwen 1.5B | 0.714 | 0.591 |
| Llama 3B | 0.586 | 0.500 |
| Qwen 7B | 0.696 | 0.691 |

Qwen 1.5B had the highest reference-panel AUROC at **0.714**. On ToolEyes,
Qwen 7B had the highest AUROC, while Llama 3B was at chance.
[Held-out uncertainty metrics][rb]

### RQ2. Does static pre-execution gating improve over matched random?

The held-out evidence showed no clear improvement. The paired intervals
for the static model-specific and shared gates included zero against
matched random. A gain over the standalone small model addresses a
different comparison, because both routing policies can benefit from
access to the fallback.

### RQ3. Does post-fault recovery gating help?

Yes in the reported recovery comparisons on three benchmarks. The Qwen
7B recovery gate gained **2.91 pp** on the RobustBench-TC reference panel,
the original-prompt gate gained **2.36 pp** on ToolMisuseBench, and the
original-prompt gate gained **2.75 pp** on BFCL. The paired intervals for
these comparisons were above zero. The BFCL structured gate gained
**2.86 pp**, with an interval that included zero. This fixed-budget
post-fault comparison is the main contribution.

### Cost per success

The experiments measured fallback calls, saved model-request times, and
reported prompt and completion tokens where available. For Qwen 7B
RobustBench-TC reference recovery, the gate made **203 versus 258**
fallback calls and completed **93 versus 85** reference matches compared
with always-fallback. Mean saved model-request time per episode was
**11.02 versus 13.24 seconds**. The replayed time and token counts support
request-level comparisons per success. Billing, GPU allocation charges,
and live controller and tool overhead were unmeasured.

The static comparisons gave no clear advantage over random selection at
the same fallback budget. Recovery showed a positive signal after a fault
was exposed, including on executable endpoints. The write-up therefore
concentrates on the post-fault decision, where the evidence supports a
claim about the selection of fallback cases.

## 2 Background and related work

Ramírez, Birch, and Titov use uncertainty in a small model's generation
for two-tier selection without training an auxiliary router
[@ramirez2024twotier]. ReDAct applies calibrated deferral to decisions in
sequential embodied-agent environments [@piatrashyn2026redact]. UQRoute-TC
applies uncertainty deferral to the retry after an observed tool fault.
Holding fallback volume fixed tests whether selecting the right episodes
matters beyond that volume.

StepGate scores proposed tool actions before execution and selectively
hands them off to a larger model [@younesi2026stepgate]. UQRoute-TC
evaluates a later decision in the tool-use sequence, using the uncertainty
of a retry after an observed fault.

UCCI maps token-level uncertainty to an estimated error probability with
isotonic regression and chooses an escalation threshold through constrained
cost optimization [@kotte2026ucci]. Here the isotonic analysis diagnoses
operating points on saved outputs and the main comparisons use the frozen
NLL rule. Mapes et al. study embedding-based tool-call routers under
distribution shift on BFCL and use simple call validity checks as a runtime
verification signal [@mapes2026lightweightrouters]. UQRoute-TC uses usability
checks for mandatory referrals and ranks usable retries by uncertainty for
optional referrals.

ToolRobustBench investigates stage-specific perturbations and failure
diagnosis [@zheng2026toolrobustbench]. The BFCL evaluates function calling
through agentic and multi-turn tasks [@patil2025bfcl]. ToolMisuseBench
provides a deterministic fault-injection sandbox, executable completion
checks, and a repair baseline [@baral2026toolmisusebench]. UQRoute-TC uses
that sandbox to compare model recovery at matched budgets and benchmark it
against repair. Kaynar, Yan, and Kingsford study silent failures, including
degraded outputs an agent treats as valid, and evaluate verification-first
oversight [@kaynar2026fabricate]. Their design measures fault detection and
grounding. UQRoute-TC measures the choice of recovery model once a fault
has been exposed.

The citation keys resolve against the [project bibliography](../references.bib).

## 3 Method

### 3.1 Post-fault uncertainty gate

Paired policies share an initial call and fault context. The smaller model
proposes a retry. Its uncertainty is whole-output mean token negative
log-likelihood, $u=-\frac{1}{T}\sum_{t=1}^{T}\log p(y_t\mid y_{<t},x)$,
where $x$ is the recovery input and $y$ is the generated retry. A higher
score indicates lower average model probability for the emitted tokens.
The gate refers a usable, scorable retry to the fallback when its score
exceeds the development-frozen cutoff. Ties retain the small retry. An
unusable call or unavailable score triggers mandatory referral in an
eligible recovery episode. Optional referrals are the extra cases selected
by score. Terminal authorization denials in the executable benchmarks
end the episode.

RobustBench-TC uses model-specific recovery thresholds. The executable
studies freeze separate cutoffs for the original and structured prompts.
The structured prompt adds the attempted call and a schema diagnostic to
the fault context. BFCL freezes separate hybrid cutoffs on the development
histories where the model can follow a failed repair.

#### What the score measures

The gate operates on one generated proposal. The token log probabilities
come from the same request that produced the retry, so obtaining the score
does not require an additional sample or a scoring model. The numerator is
the sum of the emitted-token log probabilities with a negative sign. Division
by the number of scored tokens expresses the result per token. Equivalently,
$\exp(-u)$ is the geometric mean of the assigned token probabilities.
The score concerns the text emitted for the retry, including its serialized
form. It has no direct access to whether executing the call would produce the
desired result. This is why agreement with the reference or executable task
success is scored by the evaluator separately and then joined to the
decision for analysis.

Token evidence and call usability answer separate questions. The parser
establishes whether the returned content can be interpreted as a candidate
tool call under the experiment's rules. The recorded token evidence
establishes whether the configured uncertainty score can be read from that
generation. A parsable call may have an unavailable score, and a fluent
generation can still be unexecutable or semantically incorrect. The hard
referral rule protects the route when the required inputs are missing.
Among the remaining calls the NLL ordering is a soft signal. On its own, a
high score grants no authority to retry a terminal error or change the
user's intent.

#### The frozen cutoff

Let $M$ be the set of eligible episodes requiring mandatory referral. Let
$S$ contain the eligible episodes that have usable calls and finite scores.
The gate refers the cases in $M$ and the cases $i$ in $S$ with
$u_i > \tau$, where $\tau$ was frozen on development. The strict
inequality keeps all equal scores at the cutoff on the same side.
This formulation separates how many cases must be escalated from which
additional cases the score can select. A population with many unusable retry
proposals can spend much of its fallback budget on mandatory referrals.
A setting with no accepted small-model retry offers no remaining opportunity
to rank cases into different routes.

For ToolMisuseBench and BFCL, the optional referral target was 25% of
development episodes with a usable, scored retry for the corresponding
arm. Given $n$ usable scores and a target fraction $\alpha$, the procedure
sets the desired upper-tail size to $\lfloor \alpha n\rfloor$. It selects
the adjacent score boundary in the ordered development values, accepting
ties at the cutoff. For example, the boundary lies below the targeted
upper tail when all scores are distinct. Ties can reduce the realized
development count. BFCL fits the standard and hybrid cutoffs on their
respective development histories. The latter only uses examples for which
repair leaves a recovery decision. The selected cutoffs remain fixed
when eligibility, score distributions, or the number of referrals change
in the held-out panel.

The RobustBench-TC recovery rules came from grouped development replay.
These model-specific rules were frozen in the approved protocol, including
the accept-none setting for Llama 3B. The static analysis used separately
selected operating points and a development referral cap. Both exercises
keep each base-task group together during policy selection. Treating
development thresholds as deployment limits would obscure that the same
cutoff can have different realized coverage after the score or fault mix
changes. The tables therefore use realized held-out calls throughout.

### 3.2 Matched random and always-fallback

Matched random preserves mandatory referrals and allocates the same number
of optional calls without using NLL. RobustBench-TC averages assignments
from fixed seeds within each model and endpoint. ToolMisuseBench matches
within domain and fault strata. BFCL matches within prompt arm and fault
strata. The latter two use expected outcomes under matched assignments.
Always-fallback uses the larger candidate for every eligible recovery
episode. Request accounting includes a small retry whenever required by
the policy.

#### What the random comparison holds fixed

The random policy inherits the hard referral set. Within a comparison
stratum with $n$ optional candidates and $k$ optional referrals, each
optional candidate has selection probability $k/n$ when the assignment
is drawn uniformly at that budget. The executable studies use the
expected outcome from this assignment. If $s_i$ and $f_i$ are the saved
small and fallback outcomes for case $i$, the expected optional-case
success is $(1-k/n)s_i+(k/n)f_i$. Mandatory cases use the fallback
outcome directly. This yields fractional expected completion counts,
which explains the noninteger matched-random marker in Figure 2.
RobustBench-TC uses the average across a fixed set of assignments
recorded in the protocol. In both designs, keeping the budget fixed
isolates the selection of optional cases.

The experiment accounts for post-fault serving choices using saved
responses. It pairs alternatives on the same injected episode and
preserves the original and structured histories within their respective
arms. RobustBench-TC's always-cascade replay includes the small-model
stages as well as fallback on every eligible episode. The external
studies' direct-fallback policies can skip the small retry once the fault
has been observed. An equal fallback budget therefore controls the
number of large requests for gate versus matched random. The
always-fallback tables compare realized success and large requests
without treating the policies as identical in total request cost.

### 3.3 Deterministic repair and live hybrid

Deterministic repair uses fault metadata and known schema operations. It
can reissue an unchanged call for a recoverable transient error or repair
a schema discrepancy by removing an unknown argument, renaming an alias,
or casting a value. It makes no recovery model request. The BFCL live
hybrid attempts eligible repair in the simulator. After a recoverable
repair failure it constructs a new context from the resulting state and
applies its frozen gate. This branch can execute an additional tool attempt.

The recovery rule, gate, and hybrid use different information. A rule
acts on the original call and the diagnostic error. The standard gate
acts on a newly generated retry and its token evidence. The hybrid first
allows a deterministic action to change the recovery state and then asks
for a newly conditioned model proposal if recovery is still permitted.
This sequencing matters when the first repair attempt produces another
error. The second model decision is evaluated from that new context.
BFCL keeps this stateful policy separate from the standard gate and
reports both the extra tool attempts and the fallback calls. Comparing
the hybrid with the gate evaluates the combined policy under its own
attempt budget.

## 4 Experimental setup

### 4.1 Benchmarks and endpoints

| Benchmark | Endpoint | Development and held-out grouping |
| --- | --- | --- |
| RobustBench-TC | Agreement with the clean-anchor tool-call reference after injection. ToolEyes tool-name relevance is separate. | 140 primary development groups and 59 primary held-out canonical groups. The static confirmatory analysis uses perturbed cases. |
| ToolMisuseBench | Executable sandbox task completion. The structured-prompt retry contrast uses all evaluation tasks. | 60 development tasks across 8 wording templates and 120 evaluation tasks across 15 disjoint templates. Of the evaluation tasks, 96 were retry-eligible. [Panel and evidence][tmb] |
| BFCL multi-turn Base | Primary success executes the faulted turn and matches the reference result and simulator state. Full-conversation success is secondary. | 20 development cases in 20 connected groups and 78 held-out cases in 77 groups. Each arm has 304 exposed recoverable episodes. The two unparsed initial calls per fault did not expose a fault. Authorization controls are separate. |

#### RobustBench-TC construction

The primary RobustBench-TC experiment uses single-turn tool-call records.
For static evaluation, a prepared request contains a tool catalog and task
with the selected deployment perturbation already applied. The benchmark
organizes static perturbations into observation, action, and reward
categories. The project preserves the released reference and evaluation
configuration. Clean and perturbed variants of a base task stay in the
same group, so development fitting cannot use one variant while the held-out
evaluation scores another variant from that group. The primary analysis
uses the frozen split of clean-anchored groups. The sensitivity-only groups
have a different eligibility scope, and the clean descriptive subset
has prior-exposure caveats. The confirmatory static results use perturbed
held-out rows.

The post-fault experiment starts from a clean anchor and saves the initial
small-model output. The transition writer can inject a failure in response
to an eligible first call. The runner records whether the injection occurred,
the feedback delivered to the model, and the follow-up responses. It scores
the injected episode against the original clean-anchor reference using the
pinned evaluation configuration. Transition-labelled records with no
injection are counted separately. This protects the recovery denominator
from including episodes in which the decision under study never existed.
ToolEyes remains a tool-name relevance endpoint. A valid refusal or other
reasonable response to a tool error can differ from the original reference,
so the RobustBench-TC score measures agreement under feedback.

#### ToolMisuseBench construction

ToolMisuseBench supplies a deterministic offline sandbox for tool misuse and
fault-conditioned recovery [@baral2026toolmisusebench]. The structured-feedback
experiment uses the pinned v0.2 large release, with tasks drawn from create,
read, update, and delete workflows, retrieval, file operations, and
scheduling. Its evaluation balances schema drift, rate limits, timeouts,
authorization denials, and adversarial error responses. The development and
evaluation panels use disjoint wording templates, preventing the threshold
from being fitted on alternate phrasings within an evaluation template.
The frozen data and evaluator fingerprints identify the exact sampled
panels used for this comparison.

The two prompt arms start from the same initial Qwen 7B action and the
same observed error. Each model arm has one recovery attempt. The
structured version adds the attempted arguments and a diagnostic
comparison against the exposed schema. The evaluator checks the resulting
task outcome in the sandbox. Authorization denials terminate the episode.
They remain in the whole-panel small-retry comparison but are ineligible
for a retry. This explains why the completion denominator and the
maximum number of fallback requests differ in the efficiency table.

#### BFCL construction

The BFCL extension uses multi-turn Base cases with a single first-turn user
message and a single first-turn reference call. It keeps cases with shared
normalized user turns in connected groups and freezes whole groups into
development or evaluation. The original audit would have excluded cases
with shared tool sets. Amendment 1 treats shared function catalogs as
legitimate reuse and excludes cases using prior executed case IDs,
normalized user turns, or complete reference calls. Amendment 1a records
that the public RobustBench-TC release contains related multi-turn
variants. This scope supports evaluating new cases relative to the
documented executed panels while retaining the benchmark overlap caveat.

The simulator injects a backend schema discrepancy, rate limit, timeout, or
misleading error at the first eligible call. Initial calls that cannot be
parsed never reach injection and are recorded as unexposed. In the transient
setting, ordinary dispatch resumes on a subsequent valid call. The terminal
authorization control records whether recovery was avoided and state
remained unchanged. The two prompt arms share the control path, so their
reported control records do not imply independent simulator dispatches.
Faulted-turn success compares the returned result and the simulator state
with a separately executed reference. The full-conversation metric adds a
continuation from the successful first-turn state under a shared budget.

BFCL development also tested whether the transient setting offered a useful
comparison. The registered saturation rule would switch to a persistent
fault setting if the development repair or oracle reached the specified
completion threshold in either arm. The development evidence selected the
transient setting. The held-out run used that setting and the frozen cutoffs.
The evaluation loader verified the panel and development-evidence bindings
before running and replaying the evaluation. The exact-decimal representation
used by the simulator preserves values in MathAPI references through
serialization and replay.

### 4.2 Models and serving

The cross-benchmark recovery comparison uses Qwen 7B and Qwen 14B AWQ.
RobustBench-TC also evaluates the smaller Qwen and Llama models. Model and
tokenizer revisions were pinned together. Appendix A lists the full revisions.

| Role | Checkpoint | Revision prefix |
| --- | --- | --- |
| Small model, RobustBench-TC | Qwen2.5-1.5B-Instruct | 989aa7980e4c |
| Small model, RobustBench-TC | Llama-3.2-3B-Instruct | 0cb88a4f764b |
| Small model, cross-benchmark headline | Qwen2.5-7B-Instruct | a09a35458c70 |
| Fallback | Qwen2.5-14B-Instruct-AWQ | 539535859b13 |

ToolMisuseBench and BFCL used Kaggle T4 ×2 with FP16 and vLLM 0.30.0.
RobustBench-TC's Kaggle FP16 recovery amendment used two T4s for Qwen 7B
and one T4 each for Qwen 1.5B and Llama 3B. The fallback used T4.
RobustBench-TC static fallback evidence spans Colab and Kaggle. The
serving logs record an effective temperature of 0.01.

### 4.3 Frozen design and intervals

RobustBench-TC used the approved held-out protocol for scoring, thresholds,
and group separation. The Kaggle recovery hardware amendment was approved
after static outcomes had been viewed and before held-out post-fault
outputs were available. ToolMisuseBench froze the template partitions
and arm cutoffs before evaluation. BFCL pre-registered endpoints, policies,
and a saturation rule. Amendment 1 revised the overlap exclusion rule and
froze the split before collection. Amendment 1a clarified independence.
Amendment 1b records the serving profile and implementation. Development
selected the transient setting. The held-out evaluation used it with the
frozen cutoffs.

| Benchmark | Resampling unit | Draws | Seed | Overall aggregation |
| --- | --- | ---: | ---: | --- |
| RobustBench-TC | Canonical base group, stratified by source benchmark | 2,000 | 1729 | Case-weighted within endpoint. [Evidence][rb] |
| ToolMisuseBench | Wording template, stratified by domain | 2,000 | 42 | Evaluation-task completion. [Evidence][tmb] |
| BFCL | Connected case group, with paired draws shared across faults | 2,000 | 42 | Equal weight across exposed recoverable fault strata. |

Reported 95% intervals are pointwise paired percentile intervals. The
studies use distinct endpoints and group designs, so each contrast is
reported separately.

#### Paired inference and grouping

Each comparison uses outcomes for the same underlying cases. In
RobustBench-TC the resampling draws entire canonical groups within a source
benchmark so related tool calls move together. ToolMisuseBench resamples
wording templates within domains. In BFCL a shared connected-group draw
applies to every recoverable fault stratum, preserving pairing when the
same case appears with different faults. The BFCL overall contrast
weights fault strata equally. It therefore summarizes performance over
the prescribed faults and their exposure rules, rather than a production
distribution of faults. Terminal controls are reported outside those
recovery intervals.

These bootstrap intervals reflect the evaluated groups and fixed operating
points. For example, the RobustBench-TC matched-random comparison conditions
on its recorded assignments. The intervals do not add uncertainty from
reselecting thresholds or changing the model pair. Each effect is interpreted
within its own benchmark and arm. The cross-benchmark table presents related
results without pooling tasks, equating endpoints, or treating the two BFCL
arms as independent benchmark replications.

## 5 Results

### 5.1 Gate versus matched random

| Benchmark and arm | Difference (pp) | 95% CI (pp) | Evidence |
| --- | ---: | ---: | --- |
| RobustBench-TC, Qwen 7B recovery | +2.91 | [+1.08, +5.04] | [Held-out metrics][rb] |
| ToolMisuseBench, original prompt | +2.36 | [+0.56, +4.74] | [Structured-feedback metrics][tmb] |
| BFCL, original prompt | +2.75 | [+0.51, +5.27] | [Held-out metrics][bfcl] |
| BFCL, structured prompt | +2.86 | [−0.02, +5.80] | [Held-out metrics][bfcl] |

![Four paired gate-minus-matched-random estimates and intervals](figures/gate_vs_matched_random.png)

**Figure 1.** Gate-minus-matched-random success in percentage points.
The dashed line marks zero. The structured BFCL interval extends slightly
below it. [Vector figure](figures/gate_vs_matched_random.pdf)

### 5.2 Gate versus always-fallback

| Benchmark and arm | Gate successes | Always-fallback successes | Gate fallback calls | Always-fallback calls | Difference (pp) [95% CI] | Evidence |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| RobustBench-TC, Qwen 7B recovery | 93 | 85 | 203 | 258 | +3.10 [+0.78, +5.43] | [Held-out metrics][rb] |
| ToolMisuseBench, original prompt | 87 | 80 | 30 | 96 | not computed | [Structured-feedback metrics][tmb] |
| BFCL, original prompt | 235 | 230 | 64 | 304 | +1.64 [−1.74, +5.26] | [Held-out metrics][bfcl] |

The gate made fewer fallback calls on each reported panel and had at least
as many successes in the observed samples. The RobustBench-TC success
interval is above zero, and the BFCL interval includes zero. The
ToolMisuseBench comparison is descriptive because its interval was not
pre-registered.

Across the three rows in this table, the gate used 297 fallback calls
versus 658 for always-fallback. This is 361 fewer calls (54.9%). The
aggregate counts calls across settings with different success endpoints.

#### BFCL decision breakdown

The table pairs the saved Qwen 7B retry and Qwen 14B fallback outcomes on
the same episode, grouped by the gate's recorded route. Each arm contains
304 exposed recoverable episodes. Success refers to the faulted turn.

| Prompt arm | Gate decision | Both succeed | 14B only | 7B only | Both fail |
| --- | --- | ---: | ---: | ---: | ---: |
| Original | Mandatory referral | 0 | 11 | 0 | 1 |
| Original | Optional referral | 17 | 11 | 2 | 22 |
| Original | Kept 7B | 183 | 8 | 13 | 36 |
| Structured | Mandatory referral | 0 | 23 | 0 | 9 |
| Structured | Optional referral | 31 | 21 | 9 | 28 |
| Structured | Kept 7B | 143 | 9 | 11 | 20 |

In the original arm, referrals rescued 22 failed 7B retries and lost
2 successes that 7B would have achieved, for **20 more successes** than
7B alone. Keeping 7B avoided 13 failures of 14B and missed 8 rescues,
for **5 more successes** than always using 14B. In the structured arm,
the corresponding gains were **35** (44 rescues minus 9 harms) and **2**
(11 avoided harms minus 9 missed rescues). In hindsight, 17 of the
52 original-arm optional referrals were unnecessary for faulted-turn
success because both candidates succeeded.
[Decision breakdown and source checksums](../../docs/evidence/bfcl_decision_breakdown_v1.json)

### 5.3 Repair and the BFCL hybrid

ToolMisuseBench repair and the gate each completed 87 tasks. On BFCL's
original prompt, repair completed 236 faulted turns and the gate completed
235. The paired BFCL gate-versus-repair interval included zero.

| BFCL hybrid versus gate | Difference (pp) | 95% CI (pp) | Evidence |
| --- | ---: | ---: | --- |
| Original prompt | +6.58 | [+2.53, +11.54] | [Held-out metrics][bfcl] |
| Structured prompt | +8.55 | [+3.57, +14.29] | [Held-out metrics][bfcl] |

![BFCL faulted-turn completions versus fallback calls for both prompt arms](figures/bfcl_policy_tradeoff.png)

**Figure 2.** BFCL primary successes and fallback calls by policy and arm.
The matched-random point is the expected success count at the gate's
fallback budget. In each arm the hybrid also used 56 small-model retry
calls in total and 88–90 tool attempts per fault stratum, versus 76 for
deterministic repair. Its x-position shows fallback calls only.

The hybrid used 88–90 tool attempts per arm–fault stratum, compared with
76 for deterministic repair. Its gain includes the opportunity to recover
after a failed repair. Hybrid-versus-repair comparisons are descriptive
because the preregistration specifies no interval for that contrast.

### 5.4 Structured feedback

| Benchmark, structured minus original small-model retry | Difference (pp) | 95% CI (pp) | Evidence |
| --- | ---: | ---: | --- |
| ToolMisuseBench | −15.83 | [−23.28, −8.70] | [Structured-feedback metrics][tmb] |
| BFCL | −6.91 | [−12.17, −1.97] | [Held-out metrics][bfcl] |

BFCL's structured gate needed 121 fallback calls versus 64 in the original
arm. The held-out small-model difference reversed the direction seen in
BFCL development.

### 5.5 What replicated and what did not

| What replicated | What did not |
| --- | --- |
| The reported recovery gates had paired intervals above zero against matched random on the RobustBench-TC Qwen panel and in the original ToolMisuseBench and BFCL arms. | The BFCL structured arm and the static comparisons had intervals that included zero. |
| The reported gate saved fallback calls on all three panels with equal or higher observed success. | A success interval above zero against always-fallback was established only on RobustBench-TC. The BFCL interval included zero, and the ToolMisuseBench interval was not pre-registered. The Llama 3B recovery gate also made every fallback referral. |
| Structured feedback reduced small-model retry success on both executable held-out panels. | The favorable BFCL development direction reversed on the held-out split. |

## 6 Discussion

### 6.1 Where the gate earns its fallback calls

A useful recovery gate identifies episodes with different potential
outcomes under its available models. If both proposed calls succeed, the
choice does not change measured success. The same holds if both fail.
When only one succeeds, allocation matters. Selective fallback helps
when it sends a useful fraction of the cases rescued by the large model
and retains the smaller model on cases the fallback would spoil. The
ToolMisuseBench original-prompt paired replay illustrates this directly.
The large model rescued seven cases the small retry missed and harmed
seven cases the small retry completed. The standalone retry and direct
fallback both completed 80 tasks, while the gate completed 87. Their
aggregate accuracy hides the fact that some successes belong to
different cases. The matched-random control tests the value of selecting
among those differences at equal fallback volume.

The original BFCL adversarial-error stratum offers a more specific example.
Of 76 exposed episodes, the 7B retry completed 53 and direct 14B fallback
completed 48. The NLL gate completed 56 while escalating 17 episodes.
That is the highest observed completion count among the standard learned
retry, direct fallback, gate, and matched-random policies for that stratum.
The deterministic repair and hybrid completed 59 and 65, respectively,
so their inclusion changes the policy ranking. The result shows why
always choosing the larger model can be a poor use of fallback for a
particular fault distribution. In the structured BFCL adversarial-error
arm the direct fallback did better than the small retry, and the gate
still finished more episodes than either individual model. These are
fault- and arm-specific comparisons rather than a general ranking of
model capabilities.
[BFCL per-fault and paired evidence][bfcl]

The contrast with the frozen Llama rule identifies another condition.
When every episode routes to the fallback, the rule has no optional
allocation decision left. At the opposite extreme, when only mandatory
referrals occur, there is no optional case selection to compare.
A threshold that creates a selective operating point therefore has to
be evaluated along with the share of retries eligible for score-based
selection. Even a model with good individual accuracy can offer little
value as a fallback if it succeeds on nearly the same cases as the
small model. The evidence here supports the evaluated model pairings and
operating points, while transfer to a different fallback or fault mix
remains an empirical question.

### 6.2 What the repair comparison adds

ToolMisuseBench provides errors for which there may be an obvious
recovery action. An unchanged retry can be appropriate after a transient
failure. A typed schema error can describe a repair the caller can apply
directly. The deterministic policy has access to that signal and executes
its action without a new recovery generation. The observed tie with the
gate shows that a model-only comparison can overstate the practical
case for routing. It also makes a raw completion comparison incomplete
as a measure of efficiency, because repair and the gate use different
numbers and types of requests.

The BFCL hybrid tests a different sequence of work. A successful repair
ends its recovery path. When repair fails and another attempt is allowed,
the policy can generate a retry conditioned on the post-repair state and
gate that proposal. The additional attempt creates an opportunity for
success that the standard gate or repair-only policy does not have.
The hybrid points in Figure 2 therefore describe the combination of
completion and large-model volume. A comparison of whole policies
also needs small-model retry calls and tool attempts. Hybrid versus
repair remains descriptive under the registered interval plan.

### 6.3 Interpreting structured feedback

The structured arm changes the recovery input even though the underlying
fault and tool schema are held fixed within a pair. It adds the attempted
action and schema diagnostics. In principle these fields could make
the recovery target easier to identify. They also add content that the
model must interpret, including descriptions of an unsuccessful action.
The experiment changes those fields as a bundle. It measures the effect
of the resulting prompt and leaves the contribution of each field
unidentified. Either facilitation or distraction is a possible explanation
for a particular model response, but the comparison cannot isolate
those mechanisms.

The measured decline in both held-out executable studies establishes
the direction of the effect for the evaluated small model and prompts.
It does not imply that removing structured diagnostics would always
help a model. The BFCL development contrast pointed in the other
direction, and the held-out structured gate needed more fallback calls.
In ToolMisuseBench, the gate used the same number of fallback calls in
both arms, but that count did not erase the small-model decline. A
fair prompt evaluation should compare task outcomes and the realized
referral budget together. Measuring prompt length or schema compliance
alone cannot decide whether the added context improves recovery.

### 6.4 Implications for deployment

A practitioner can start by identifying observable, recoverable errors
and keeping terminal cases outside the retry policy. Deterministic repair,
unconditional retry, and direct fallback provide practical baselines.
If the fault response reliably suggests a safe repair, the benchmark
tie makes repair a useful first comparison. When the small and large
models succeed on different cases, a gate can be evaluated against
matched random with the same mandatory referrals and large-model budget.
This checks whether routing is learning which cases to escalate rather
than measuring the value of access to the fallback.

For a deployment decision, retain the actual cost counters, including
the small retries that are needed to score candidates and the tool
attempts made by a hybrid. Separate model timing from controller and
tool timing. These experiments report the former and leave production
latency and billing to a future serving measurement. A development
cutoff or calibration map can be used as a starting operating point,
then checked on new groups and the endpoint that the deployed system
must satisfy. The static results are a reason to evaluate uncertainty
gating at that operating point against a budget-matched control before
using it on all requests.

### 6.5 Static routing and calibration

Static intervals against matched random included zero. The monotonic
isotonic map can shift cutoff behavior and create ties. The replay
therefore diagnoses the operating point and tie handling.

## 7 Limitations

- **Endpoint scope.** RobustBench-TC measures reference agreement. The
  executable endpoints use a sandbox or simulator. BFCL's primary result
  covers the faulted turn, with full-conversation success as a secondary
  endpoint.
- **Fallback and cost scope.** The fallback comes from the Qwen family.
  Model requests and saved timing or tokens account for part of policy
  cost. Billing and live orchestration overhead were unmeasured.

- **Benchmark overlap.** BFCL Amendment 1a identifies partial overlap with
  multi-turn variants in the public RobustBench-TC release. The
  RobustBench-TC runs here used single-turn rows, and the BFCL panel was new
  to the documented executed populations. [Amendment 1a][overlap]
- **Collection settings.** vLLM clamped the temperature to 0.01.
  Timing and calibration can depend on serving configuration. The BFCL
  record also documents the nonfatal wrapt startup warning and the
  exact-decimal handling of BFCL MathAPI values.

- **Panel coverage.** ToolMisuseBench exhausted the unused-template budget
  for a fresh replication on the pinned release. BFCL development hints
  can reverse on the held-out split.

- **Hybrid effort and inference.** The hybrid can make an extra tool
  attempt. Its contrast against repair is descriptive, and the reported
  intervals are pointwise.

## 8 Conclusion and future work

Post-fault uncertainty gating improved case selection relative to matched
random on the RobustBench-TC Qwen panel and the original-prompt
ToolMisuseBench and BFCL panels. The reported gate reduced fallback calls.
The static comparisons, competitive repair rules, and structured-feedback
declines delimit where the evidence supports gating. Future work can test
a second fallback family, replay calibration when the required archives
are available, and use larger group-separated panels to resolve the
uncertain contrasts. [Cross-benchmark summary](../../docs/REPORT_RESULTS_SUMMARY.md)

## System demonstration

The CPU-only web demo replays verified BFCL held-out decisions from both
prompt arms. Select a case, fault, and prompt arm to inspect the recorded
tool error, Qwen 7B retry, mean token NLL, frozen cutoff, referral type,
chosen route, and outcome. The current episode view also shows the cached
Qwen 14B response evaluated under always-fallback and the recorded
faulted-turn success for each episode policy. The summary table gives
faulted-turn recoveries, full-conversation completions, and fallback calls
for the selected arm. The app reads a checksummed snapshot and runs no
live inference or tool execution. [Snapshot checksum](../../app/data/bfcl_replay.json.gz.sha256)

The **Featured examples** selector opens two original-prompt cases. The
default rescue (`multi_turn_base_107`, schema drift) shows a failed 7B retry.
Its NLL of **0.01598** exceeded the frozen cutoff of **0.01029**, so the
gate made an optional referral to Qwen 14B, which recovered the faulted
turn. The smart keep (`multi_turn_base_100`, adversarial error) has NLL
**0.00178** below the same cutoff. The gate kept the successful 7B retry,
and the cached 14B alternative failed. These cases illustrate both
directions of the gate decision. Some escalations were unnecessary in
hindsight for the primary endpoint. Both candidates succeeded on 17 of
the original arm's 52 optional referrals.

![Default schema-drift rescue in the BFCL replay. The Featured examples selector also opens the adversarial-error smart keep, where 7B succeeds and 14B fails.](figures/demo_replay.png){width=92%}

Run `docker compose up --build` from the repository root. For a local
Python run, install the demo dependencies with
`python -m pip install -r app/requirements.txt` and start the server with
`python -m uvicorn app.main:app`. Either command serves the demo at
`http://localhost:8000`. [Demo instructions](../../README.md#demo-replay-of-verified-held-out-decisions)

## Appendix A. Reproducibility

### A.1 Revisions and replay

| Evidence stream | Pinned revision or commit | Replay and entry point |
| --- | --- | --- |
| RobustBench-TC | Benchmark d5d03180de41eb30a6c796d04a9bfbd9dad85c1d. Verified results commit 3e522183e0f121bd3c8cd0c5ca1b15485b9448ed. | [CPU audit](../../docs/PROGRESS.md#final-development-replay-and-held-out-results) · [Held-out scorer](../../tools/held_out_evaluation_v1/summarize_results.py) · [Kaggle notebook generator](../../tools/held_out_evaluation_v1/build_kaggle_notebook.py) |
| ToolMisuseBench | Project 3e522183e0f121bd3c8cd0c5ca1b15485b9448ed. Evaluator b6ee3412f98d2058ee487e182a72b26c58046d51. | [CPU verification record][tmb-design] · [Kaggle notebook](../../notebooks/UQRoute_TC_Main_Experiments_Kaggle.ipynb) · [Archive and dataset hashes][tmb] |
| BFCL development | f088271ab7802099e77963c01b9f6bf46164023d | [CPU replay record](../../docs/evidence/replay_verification.txt) · [Development notebook](../../notebooks/UQRoute_TC_BFCL_Development_Kaggle.ipynb) |
| BFCL evaluation | feb557341a9b97d88699beb9a066cae28fc29048 | [Exact CPU replay][bfcl-replay] · [Evaluation notebook](../../notebooks/UQRoute_TC_BFCL_Evaluation_Kaggle.ipynb) · [Panel and runtime][bfcl-panel] |

### A.2 Full model and tokenizer revisions

- **Qwen2.5-1.5B-Instruct** — `989aa7980e4cf806f80c7fef2b1adb7bc71aa306`
- **Llama-3.2-3B-Instruct** — `0cb88a4f764b7a12671c53f0838cd831a0843b95`
- **Qwen2.5-7B-Instruct** — `a09a35458c702b33eeacc393d103063234e8bc28`
- **Qwen2.5-14B-Instruct-AWQ** — `539535859b135b0244c91f3e59816150c8056698`

[Model configuration](../../docs/config/task1_single_sample_v1.json) · [ToolMisuseBench profiles][tmb] · [BFCL profiles][bfcl-panel]

### A.3 Committed evidence fingerprints

The SHA-256 values below cover the exact committed JSON files. The evidence
also records input archive and configuration hashes where available.

| Evidence file | SHA-256 |
| --- | --- |
| [RobustBench-TC held-out metrics][rb] | faf33c02b6ff5596a7e4ba6137c44788297536ed6aff31e824865bba465d0535 |
| [ToolMisuseBench structured-feedback metrics][tmb] | dda8090ab3cb5a8bc309ef5eb96a9380820735a1a73c1657902721f4c7dc9c87 |
| [BFCL development][bfcl-dev] | c28b423f713449260f55630926ec88782b7a4586e5d1a3c1ff561b43324282fb |
| [BFCL evaluation][bfcl] | 8880541c1a4f5bba4fd118d13515cf2e1b249a9e7857a0219ebdc89237c1c532 |
| [Calibration baseline][calibration] | bf677590a011c8fc842862d425261ff5a5cf593d62f7860d33c6fa4abd965fd0 |
| [ToolMisuseBench feasibility audit](../../docs/evidence/toolmisusebench_v2_feasibility.json) | 04bf83fd49ae34e71512fb9594fa78ac995f6b4c878c10d96c4bc6ee4882f4ca |

The [figure script](make_figures.py) reads committed evidence JSONs and
requires the project's analysis extra. From the repository root, run

~~~bash
python paper/capstone_report/make_figures.py
~~~

### A.4 Evidence index

Sources supporting the research questions, method, setup, and discussion.

| Source | Link |
| --- | --- |
| RobustBench-TC held-out metrics, timing, and policy comparisons | [Open source](../../docs/evidence/held_out_summary_metrics_v1.json) |
| ToolMisuseBench structured-feedback evidence and profiles | [Open source](../../docs/evidence/toolmisusebench_structured_feedback_v1.json) |
| BFCL held-out policy, fault, and interval evidence | [Open source](../../docs/evidence/bfcl_evaluation_v1.json) |
| RobustBench-TC held-out protocol and thresholds | [Open source](../../docs/config/held_out_protocol_v1.json) |
| BFCL preregistration, endpoints, and amendments | [Open source](../../docs/research_track_v1/BFCL_MULTITURN_RECOVERY_PREREGISTRATION.md) |
| Project proposal and benchmark scope | [Open source](../../docs/PROJECT_TASKS.md) |
| RobustBench-TC held-out results and replay scope | [Open source](../../docs/research_track_v1/HELD_OUT_RESULTS_V1.md) |
| RobustBench-TC isotonic calibration evidence | [Open source](../../docs/evidence/calibration_baseline_v1.json) |
| BFCL retry, cutoff, and comparator implementation | [Open source](../../tools/bfcl_recovery_v1/experiment.py) |
| BFCL development evidence and frozen cutoffs | [Open source](../../docs/evidence/bfcl_development_v1.json) |
| Uncertainty-method configuration | [Open source](../../docs/config/task2_uncertainty_v1.json) |
| Grouped development replay | [Open source](../../docs/PROGRESS.md#final-development-replay-and-held-out-results) |
| Static operating points | [Open source](../../docs/config/static_operating_points_v1.json) |
| RobustBench-TC comparator and summarizer | [Open source](../../tools/held_out_evaluation_v1/summarize_results.py) |
| ToolMisuseBench design, policy details, and CPU verification | [Open source](../../docs/research_track_v1/TOOLMISUSEBENCH_STRUCTURED_FEEDBACK_V1.md) |
| Frozen split | [Open source](../../docs/splits/group_split_v1.json) |
| BFCL frozen panel, overlap audit, and model profiles | [Open source](../../config/bfcl_multiturn_panel_v1.json) |
| Transition protocol | [Open source](../../docs/PROTOCOL.md) |
| BFCL evaluation replay record | [Open source](../../docs/evidence/replay_verification_evaluation.txt) |
| Model configuration | [Open source](../../docs/config/task1_single_sample_v1.json) |
| RobustBench-TC Kaggle recovery amendment | [Open source](../../docs/config/held_out_recovery_kaggle_t4_fp16_v1.json) |
| Figure 2 vector PDF | [Open source](figures/bfcl_policy_tradeoff.pdf) |
| Template audit | [Open source](../../docs/evidence/toolmisusebench_v2_feasibility.json) |

### A.5 Build the report

Install Pandoc with citeproc and a PDF engine. The script defaults to
XeLaTeX, so a LaTeX installation with the Pandoc template packages and
DejaVu fonts is needed for that default. From the repository root, run

~~~sh
sh paper/capstone_report/build.sh
~~~

The script uses the committed figures and the bibliography to create
report.pdf and report.docx in this directory. Set PANDOC_PDF_ENGINE to
another installed Pandoc-compatible engine if needed. The build uses
saved artifacts and does not run model inference.

[rb]: ../../docs/evidence/held_out_summary_metrics_v1.json
[rb-report]: ../../docs/research_track_v1/HELD_OUT_RESULTS_V1.md
[protocol]: ../../docs/config/held_out_protocol_v1.json
[rb-runtime]: ../../docs/config/held_out_recovery_kaggle_t4_fp16_v1.json
[tmb]: ../../docs/evidence/toolmisusebench_structured_feedback_v1.json
[tmb-design]: ../../docs/research_track_v1/TOOLMISUSEBENCH_STRUCTURED_FEEDBACK_V1.md
[bfcl]: ../../docs/evidence/bfcl_evaluation_v1.json
[bfcl-dev]: ../../docs/evidence/bfcl_development_v1.json
[bfcl-panel]: ../../config/bfcl_multiturn_panel_v1.json
[bfcl-prereg]: ../../docs/research_track_v1/BFCL_MULTITURN_RECOVERY_PREREGISTRATION.md
[overlap]: ../../docs/research_track_v1/BFCL_MULTITURN_RECOVERY_PREREGISTRATION.md#amendment-1a-wording-only-pre-run
[bfcl-replay]: ../../docs/evidence/replay_verification_evaluation.txt
[calibration]: ../../docs/evidence/calibration_baseline_v1.json

# References
