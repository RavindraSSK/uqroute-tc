# Qwen 7B recovery policy candidate

The Qwen 14B AWQ T4 collection completed 834 paired development episodes. The
primary reference-compliance panel contains 618 episodes from 103 canonical
groups. ToolEyes relevance accounts for the other 216 pairs. Six separate
plans ended before fault injection.

## Development decision

Use the saved post-fault Qwen 7B whole-output mean token negative log-likelihood.
Accept a complete response with a canonical parsed call at or below
`0.1824134313792493`. For another known returned outcome, escalate once to
Qwen 14B AWQ using the identical fault-conditioned messages. The fallback is
terminal. The recovery controller stops an episode on unresolved injection or
submission evidence and preserves the corresponding status.

The threshold is the inclusive quantile from all 618 primary reference
development episodes, with a 75% training escalation target and intact ties.
The full development fit escalates 463 cases. The five-fold results below
fit each threshold on its training groups and report the realized escalation
count on validation groups. The target was chosen after development inspection.
In the exploratory sweep, the 65%, 75%, and 90% training targets produced
192, 199, and 199 matches with 403, 465, and 557 fallback calls, respectively.

## Five-fold development replay

| Policy | Reference matches | 14B calls | All policy calls | Calls per match |
|---|---:|---:|---:|---:|
| Qwen 7B only | 84/618 | 0 | 1,236 | 14.71 |
| Automatic escalation only | 183/618 | 365 | 1,601 | 8.75 |
| Mean-NLL gate | 199/618 | 465 | 1,701 | 8.55 |
| Always cascade | 190/618 | 618 | 1,854 | 9.76 |

Automatic escalation covers known replies whose evidence is incomplete, whose
canonical parser provides no call, or whose mean NLL is unavailable. Random
routing retained those 365 automatic referrals and matched the gate's
additional count in each fold. Its ten runs averaged 186.4 matches.

The gate's reference-match difference versus always cascade was +1.46
percentage points. The conditional 95% percentile interval was −0.32 to +3.40
points. The interval uses 2,000 paired bootstrap draws of canonical groups
within benchmark and conditions on fixed development fold decisions.
It captures sampling variability across groups at those decisions.

The call and token totals charge one initial attempt and one post-fault small
attempt per episode, plus a fallback attempt when selected. Initial responses
reused across multiple fault scenarios are charged separately in the simulated
policy. Stage-level saved request seconds come from recorded L4 and T4 requests
and describe cumulative request time. Live cascade timing, billed GPU time,
router overhead and monetary rates retain separate measurement requirements.
Reference matching is the outcome scored here. The study models fault
feedback in prompts and uses saved model responses.

## Replay and held-out scope

The development replay accepts the original T4 evidence ZIP and the verified
T4 scoring ZIP as inputs and writes a new results ZIP.

```bash
python tools/development_audits/qwen7b_recovery_routing_v1/replay.py \
  --raw-archive /path/to/uqroute_qwen7b_remaining_fallback_3a9a712c.zip \
  --score-archive /path/to/UQRoute_TC_T4_Final_Scoring.zip \
  --output /path/to/UQRoute_TC_Qwen7B_Recovery_Policy.zip
```

The generated `policy.json` SHA-256 is
`bdde4eb67ae3e3bbc892cc0d8915e0f5b06b3a73a49683f718abcb07424b5af5`.
This fixes the candidate for the scoped Qwen 7B primary reference analysis.
The split manifest identifies 44 primary reference test groups and 15
ToolEyes test groups before checking initial-call eligibility. The replay
uses development responses and reads the split manifest for group counts.
The shared protocol and held-out execution stage retain their existing
readiness requirements, including a record of prior clean-case exposure.
