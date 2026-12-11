# N2 · Risk-controlled cutoff (Learn then Test) · v1

**Status: post-hoc.** Written after the held-out results of every arm were
seen. It is not preregistered and is reported as a post-hoc analysis. The
procedure and every parameter below are fixed in this file, in its own
commit, before any N2 number is computed. It sends no new model request.

## Question

The registered gate refers the top 25% of scored development retries. That
rule fixes a referral rate, not an error rate. Can the same uncertainty
score instead be given a cutoff that comes with a stated guarantee on the
failures it lets through, and what does that guarantee cost in referrals
and success on held-out data?

## Risk

For a cutoff λ, the gate keeps a small-model retry when it is scored and its
mean token NLL is at most λ, and refers it otherwise (unscored retries are
always referred, as registered).

**Silent failure** of an episode: the gate keeps the small retry and that
retry fails the registered primary endpoint. A silent failure is never seen
by the large model, so it is the error the gate is responsible for.

The unit is the **case group** (the registered bootstrap unit), because the
four faults of one case share an initial request and are not independent.
A group's loss is the fraction of its exposed recoverable episodes that are
silent failures, in [0, 1]; only groups with at least one exposed
recoverable episode count. The risk R(λ) is the expected group loss. It
never decreases as λ grows.

## Procedure (Learn then Test, Angelopoulos et al., 2021)

- **Calibration data:** the development episodes of each arm, in the frozen
  setting of its pair, exactly as committed under
  `docs/evidence/amendment6/dev/`.
- **Candidate cutoffs:** −∞ (refer every scored retry), then every distinct
  scored development NLL in increasing order, then +∞ (refer only unscored
  retries).
- **p-value** for H₀: R(λ) > α: the Hoeffding–Bentkus p-value on the group
  losses, p = min(exp(−n·h(min(R̂, α), α)), e·P(Bin(n, α) ≤ ⌈n·R̂⌉)), with
  h(a, b) = a·ln(a/b) + (1 − a)·ln((1 − a)/(1 − b)), R̂ the mean group loss
  and n the number of counted groups.
- **Fixed-sequence testing** from the strictest cutoff (−∞) upward, at level
  δ, stopping at the first cutoff not rejected. The chosen cutoff is the
  largest rejected one. If −∞ is not rejected, no cutoff is certified at
  that α.
- **δ = 0.10** and **α ∈ {0.10, 0.15, 0.20, 0.25, 0.30}.**

Guarantee, if the held-out groups are exchangeable with the development
groups: with probability at least 1 − δ over the development draw, the
held-out risk of the chosen cutoff is at most α.

## Arms

`A.BFCL.original`, `A.BFCL.structured` and `B.BFCL.original`, in the frozen
setting of each pair (transient for A, persistent for B).

## Held-out report

For every arm and α, applied once to the saved held-out responses:

1. the chosen cutoff and its development referral rate;
2. held-out silent-failure risk (group mean) with a 95% group-bootstrap
   interval, and whether the point estimate is at most α;
3. held-out referral rate, gate success, matched-random success at the
   same per-fault referral rate, and gate − matched random with its
   interval (fault-macro, as registered);
4. the same quantities for the registered 25% cutoff, for comparison.

Intervals use 2,000 paired group-bootstrap draws, seed 42, over the same
group list as the registered intervals. At the registered cutoff the
recomputed routes and gate success must equal the saved ones, or the
analysis stops.

## Limits stated in advance

There are only 20 development groups per arm, so the Hoeffding–Bentkus
bound is loose and small α may not be certifiable at all. That outcome is
reported as it is. Pair B has 37 exposed held-out groups and fewer exposed
development groups. The guarantee concerns this panel and these faults only.
