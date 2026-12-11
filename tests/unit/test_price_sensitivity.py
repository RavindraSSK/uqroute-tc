import json
import zipfile

import pytest

from tools.analysis_v1 import price_sensitivity as ps
from tools.bfcl_recovery_v1.simulator import RECOVERABLE

PRICES = {"small": {"input": 1.0, "output": 2.0}, "fallback": {"input": 3.0, "output": 6.0}}


def usage(prompt, completion):
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
    }


def test_price_is_per_million_tokens():
    assert ps.price(usage(1_000_000, 500_000), {"input": 0.08, "output": 0.28}) == pytest.approx(
        0.22
    )


def write_calls(path, rows):
    with zipfile.ZipFile(path, "w") as z:
        for row in rows:
            for role, tokens in (("small", usage(1000, 10)), ("fallback", usage(1000, 10))):
                for policy in ("standard", "hybrid"):
                    episode = f"{row['case_id']}/{row['fault']}/original"
                    z.writestr(
                        f"calls/transient/{role}/{episode}/{policy}.json",
                        json.dumps({"response": {"usage": tokens}}),
                    )


def row(case, fault, route, p, hybrid_calls):
    ok = {"success": True}
    return {
        "case_id": case,
        "group": case,
        "fault": fault,
        "arm": "original",
        "exposed": True,
        "route": route,
        "policies": {
            "small": ok,
            "fallback": ok,
            "gate": ok,
            "repair": ok,
            "matched_random": {"success": 1.0, "fallback_probability": p},
            "hybrid": {"success": True, "model_calls": hybrid_calls},
        },
    }


def test_policies_pay_only_for_the_calls_they_use(tmp_path):
    rows = [
        row("c1", "timeout", "optional", 0.5, {"small_retry": 0, "fallback": 0}),
        row("c2", "timeout", "small", 0.5, {"small_retry": 1, "fallback": 1}),
    ]
    write_calls(tmp_path / "calls.zip", rows)
    with zipfile.ZipFile(tmp_path / "calls.zip") as calls:
        out = ps.episodes(rows, "original", calls, "transient", PRICES)
    small, fallback = (
        ps.price(usage(1000, 10), PRICES["small"]),
        ps.price(usage(1000, 10), PRICES["fallback"]),
    )
    assert out[0]["dollars"]["gate"] == pytest.approx(small + fallback)  # referred
    assert out[1]["dollars"]["gate"] == pytest.approx(small)  # kept
    assert out[0]["dollars"]["matched_random"] == pytest.approx(small + 0.5 * fallback)
    assert out[0]["dollars"]["hybrid"] == 0.0  # repair handled it, no model call
    assert out[1]["dollars"]["hybrid"] == pytest.approx(small + fallback)
    assert out[0]["dollars"]["repair"] == 0.0
    assert out[0]["tokens"]["gate_fallback"] == 1010 and out[1]["tokens"]["gate_fallback"] == 0


def test_break_even_ratio_is_one_minus_referral_rate_at_equal_tokens():
    records = []
    for fault in RECOVERABLE:
        for i, referred in enumerate((True, False, False, False)):
            tokens = {
                "small": 100,
                "fallback": 100,
                "gate_fallback": 100 if referred else 0,
                "prompt": 190,
                "total": 200,
            }
            records.append(
                {
                    "group": f"{fault}{i}",
                    "fault": fault,
                    "tokens": tokens,
                    "success": {name: 1.0 for name in ps.POLICIES},
                    "dollars": {name: 1.0 for name in ps.POLICIES},
                }
            )
    m = ps.metrics(records)
    assert m["break_even_small_to_fallback_price_ratio"] == pytest.approx(0.75)
    assert m["prompt_token_share"] == pytest.approx(0.95)
    assert m["relative_cost.gate_vs_fallback"] == pytest.approx(1.0)
    assert m["dollars_per_1k_extra_successes.gate"] is None  # no extra success
