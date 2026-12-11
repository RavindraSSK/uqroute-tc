import json
import zipfile

import pytest

from tools.analysis_v1 import fault_breakdown as fb
from tools.bfcl_recovery_v1.simulator import RECOVERABLE, TERMINAL

CALL = {"tool_name": "ls", "args": {"a": True}}
OTHER = {"tool_name": "pwd", "args": {}}


def policy(success, actions=()):
    return {"success": success, "actions": list(actions)}


def row(case, fault, route, small, fallback, *, fallback_actions=(OTHER,), arm="original"):
    gate = fallback if route in ("optional", "mandatory") else small
    return {
        "case_id": case,
        "group": case,
        "fault": fault,
        "arm": arm,
        "exposed": True,
        "route": route,
        "error": {"code": "x", "message": "m", "details": {}},
        "effective_initial": CALL,
        "policies": {
            "small": policy(small, [OTHER]),
            "fallback": policy(fallback, fallback_actions),
            "gate": policy(gate),
            "matched_random": {"success": 0.5 * (small + fallback)},
            "repair": policy(True, [CALL]),
            "hybrid": policy(True),
            "oracle": {"success": small or fallback},
        },
    }


def test_anatomy_counts_each_outcome_once():
    rows = [
        row("c1", "timeout", "optional", False, True),  # rescued
        row("c2", "timeout", "optional", False, False),  # referred in vain
        row("c3", "timeout", "optional", True, False),  # referral broke a success
        row("c4", "timeout", "small", False, True),  # missed rescuable
        row(
            "c5", "timeout", "small", False, False, fallback_actions=(CALL,)
        ),  # both fail, repeats initial
        row("c6", "timeout", "mandatory", True, True),
    ]
    a = fb.anatomy(rows)
    assert a == {
        "exposed": 6,
        "small_failures": 4,
        "rescuable": 2,
        "fallback_breaks_small_success": 1,
        "referred": 4,
        "referred_mandatory": 1,
        "referred_small_failed": 2,
        "rescued": 1,
        "referred_in_vain": 1,
        "referral_broke_success": 1,
        "missed_rescuable": 1,
        "both_fail_fallback_repeats_initial": 1,
    }


def test_breakdown_skips_terminal_and_unexposed_and_reports_every_fault():
    rows = [
        row(f"c{i}", fault, "optional" if i % 2 else "small", i % 3 == 0, True)
        for i, fault in enumerate(RECOVERABLE * 3)
    ]
    rows.append(row("t", TERMINAL, None, False, False))
    rows.append(row("u", RECOVERABLE[0], "small", False, True) | {"exposed": False})
    result = fb.breakdown(rows, "original")
    assert set(result["per_fault"]) == set(RECOVERABLE)
    assert sum(f["anatomy"]["exposed"] for f in result["per_fault"].values()) == 3 * len(
        RECOVERABLE
    )
    assert result["anatomy_total"]["exposed"] == 3 * len(RECOVERABLE)
    gain = result["intervals"]["gate-matched_random"]
    assert set(gain) == set(RECOVERABLE) | {"overall"}
    macro = sum(result["per_fault"][f]["rates"]["gate"] for f in RECOVERABLE) / len(RECOVERABLE)
    assert result["fault_macro_rates"]["gate"] == pytest.approx(macro)


def test_examples_follow_the_fixed_rule(tmp_path):
    long = {"tool_name": "find", "args": {"name": "a very long argument value", "path": "/x"}}
    rows = [
        row("c2", "timeout", "optional", False, True),
        row("c1", "timeout", "optional", False, True, fallback_actions=(long,)),
        row("c3", "timeout", "small", True, True),
    ]
    archive = tmp_path / "calls.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for r in rows:
            z.writestr(
                f"calls/transient/small/{r['case_id']}/timeout/original/standard.json",
                json.dumps({"response": {"nll": 0.5}}),
            )
    with zipfile.ZipFile(archive) as calls:
        picked = {e["kind"]: e for e in fb.examples(rows, "original", calls, "transient")}
    assert picked["rescued"]["case_id"] == "c2"  # shorter actions win over the lower case id
    assert picked["rescued"]["candidates"] == 2
    assert picked["rescued"]["small_retry_nll"] == 0.5
    assert "referred_in_vain" not in picked
