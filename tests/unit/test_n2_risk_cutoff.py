from math import e, inf

import pytest

from tools.analysis_v1 import n2_risk_cutoff as n2
from tools.bfcl_recovery_v1.simulator import RECOVERABLE


def rec(group, fault, nll, small_ok, fallback_ok=1.0):
    return {
        "group": group,
        "fault": fault,
        "nll": nll,
        "small_ok": small_ok,
        "fallback_ok": fallback_ok,
        "seconds": {"small": 0.0, "fallback": 0.0},
    }


def test_hb_pvalue_zero_loss_is_the_hoeffding_term():
    # with no observed loss, Hoeffding gives (1 - alpha)^n, and Bentkus e * (1 - alpha)^n
    assert n2.hb_pvalue([0.0] * 20, 0.15) == pytest.approx(0.85**20)
    assert n2.hb_pvalue([0.0] * 20, 0.10) == pytest.approx(0.9**20)


def test_hb_pvalue_uses_bentkus_when_smaller():
    losses = [1.0] + [0.0] * 39  # risk 0.025 well below alpha
    alpha = 0.2
    bentkus = e * (0.8**40 + 40 * 0.2 * 0.8**39)
    assert n2.hb_pvalue(losses, alpha) <= bentkus + 1e-15
    assert n2.hb_pvalue([0.5] * 10, 0.2) == 1.0  # risk above alpha: never rejected


def test_routes_and_silent_failures():
    r = rec("g", "timeout", 0.5, 0.0)
    assert n2.route(r, 0.4) == "optional" and n2.silent(r, 0.4) == 0.0
    assert n2.route(r, 0.6) == "small" and n2.silent(r, 0.6) == 1.0
    assert n2.route(rec("g", "timeout", None, 0.0), inf) == "mandatory"


def test_group_losses_average_within_group():
    rs = [
        rec("g1", "timeout", 0.1, 0.0),
        rec("g1", "rate_limit", 0.1, 1.0),
        rec("g2", "timeout", 0.1, 0.0),
    ]
    assert sorted(n2.group_losses(rs, 1.0)) == [0.5, 1.0]
    assert n2.group_losses(rs, -inf) == [0.0, 0.0]


def test_learn_then_test_stops_at_first_unrejected_cutoff():
    # 40 groups; the low-NLL half succeeds, the high-NLL half fails
    dev = [rec(f"g{i}", "timeout", i / 100, float(i < 20)) for i in range(40)]
    cutoff, tested = n2.learn_then_test(dev, alpha=0.2, delta=0.1)
    # every cutoff below the first failure (0.20) keeps no failure: risk 0
    assert cutoff is not None and cutoff >= 0.19
    losses = n2.group_losses(dev, cutoff)
    assert n2.hb_pvalue(losses, 0.2) <= 0.1
    assert tested >= 2
    assert n2.learn_then_test(dev[:5], alpha=0.1, delta=0.1) == (None, 1)  # too few groups


def test_held_out_risk_weights_each_group_once_per_draw():
    rs = []
    for fault in RECOVERABLE:
        rs.append(rec("a", fault, 0.1, 0.0))  # group a: every kept retry fails
        rs.append(rec("b", fault, 0.1, 1.0))
    out = n2.held_out(rs, 1.0, {"a", "b"})
    assert out["silent_failure_risk"]["estimate"] == pytest.approx(0.5)
    assert out["referral_rate"]["estimate"] == 0.0
    low, high = out["silent_failure_risk"]["ci95"]
    assert 0.0 <= low <= 0.5 <= high <= 1.0
