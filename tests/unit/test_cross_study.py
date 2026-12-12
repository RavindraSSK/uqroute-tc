import pytest

from tools.analysis_v1 import cross_study as cs
from tools.bfcl_recovery_v1.simulator import RECOVERABLE, TERMINAL


def rates(**overrides):
    base = dict(
        small=0.6,
        fallback=0.7,
        gate=0.72,
        matched_random=0.70,
        repair=0.7,
        hybrid=0.75,
        oracle=0.78,
    )
    return base | overrides


def test_derived_headroom_and_capture():
    d = cs.derived(rates())
    assert d["gate_minus_matched_random"] == pytest.approx(0.02)
    assert d["headroom.oracle_minus_matched_random"] == pytest.approx(0.08)
    assert d["capture"] == pytest.approx(0.25)
    assert d["rescuable"] == pytest.approx(0.18)
    assert d["fallback_minus_small"] == pytest.approx(0.1)


def test_derived_rejects_disagreeing_registration_and_handles_no_headroom():
    with pytest.raises(ValueError):
        cs.derived(rates(), registered=0.05)
    assert cs.derived(rates(oracle=0.70))["capture"] is None


def summary(counts, exposed=10):
    return {
        "by_arm_and_fault": {
            "original": {
                f: {
                    "exposed": exposed,
                    "policies": {p: {"primary_successes": counts[p]} for p in cs.POLICIES},
                }
                for f in RECOVERABLE
            }
        },
        "fault_macro_rates": {
            "original": {p: {"primary_successes": counts[p] / exposed} for p in cs.POLICIES}
        },
    }


def test_summary_rates_checks_committed_macro():
    counts = dict(small=6, fallback=7, gate=7, matched_random=7, repair=7, hybrid=8, oracle=8)
    s = summary(counts)
    assert cs.summary_rates(s, "original")["oracle"] == pytest.approx(0.8)
    s["fault_macro_rates"]["original"]["gate"]["primary_successes"] = 0.9
    with pytest.raises(ValueError):
        cs.summary_rates(s, "original")


def test_episodes_skip_unexposed_and_terminal():
    def row(fault, exposed=True, arm="original"):
        return {
            "group": "g",
            "fault": fault,
            "arm": arm,
            "exposed": exposed,
            "policies": {p: {"success": 1} for p in cs.POLICIES},
        }

    rows = [
        row(RECOVERABLE[0]),
        row(RECOVERABLE[1], exposed=False),
        row(TERMINAL),
        row(RECOVERABLE[2], arm="structured"),
    ]
    assert len(cs.episodes(rows, "original")) == 1


def test_committed_result_matches_registered_gains():
    result = cs.analyse()
    original = result["studies"]["original"]["arms"]["original"]
    assert original["exposed"] == 304
    gain = original["registered_gate_minus_matched_random"]["estimate"]
    assert gain == pytest.approx(0.027517704370197443)
    assert original["intervals"]["headroom.oracle_minus_matched_random"]["ci95"][0] > 0
    c = result["studies"]["C"]["arms"]["original"]
    assert c["intervals"]["capture"]["ci95"][0] > 0
    assert set(result["studies"]) == {"original", "A", "B", "C"}
