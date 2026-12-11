from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.experiment import STRIPPED_FEEDBACK, feedback
from tools.modal_runner import n1_collection as n1

CASE = SimpleNamespace(schemas={"ping": ("Owner", {"parameters": {"properties": {"n": {"type": "integer"}},
                                                                   "required": ["n"]}})})
ACTION = {"tool_name": "ping", "args": {"n": "1", "legacy_parameter": True}}
ERRORS = [
    {"code": "unknown_argument", "message": "Backend argument validation failed.",
     "details": {"unknown": ["legacy_parameter"]}},
    {"code": "rate_limit", "message": "Temporary rate limit. Retry once after the retry hint.",
     "details": {"retry_after_seconds": 1}},
    {"code": "timeout", "message": "The tool did not execute before the deadline.", "details": {}},
    {"code": "ambiguous_error", "message": "Temporary status mismatch: the tool may report the requested item as unavailable.",
     "details": {}},
]


def test_registered_stripped_string_matches_config():
    assert run.read(n1.CONFIG)["stripped_feedback"] == STRIPPED_FEEDBACK == "Tool execution error. Propose one recovery call."


@pytest.mark.parametrize("error", ERRORS)
def test_stripped_replaces_only_the_feedback_message(error):
    base = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    stripped = feedback(base, CASE, ACTION, "call", error, "stripped")
    original = feedback(base, CASE, ACTION, "call", error, "original")
    assert stripped[:-1] == original[:-1]
    assert stripped[-1] == {"role": "user", "content": STRIPPED_FEEDBACK}
    # The registered original text is unchanged.
    assert original[-1]["content"] == f"Tool execution error: {run.canonical(error)}. Propose one recovery call."
    assert error["message"] not in stripped[-1]["content"] and error["code"] not in stripped[-1]["content"]


def test_structured_feedback_is_unchanged():
    base = [{"role": "user", "content": "u"}]
    content = feedback(base, CASE, ACTION, "call", ERRORS[0], "structured")[-1]["content"]
    assert content.startswith("Tool execution error: ")
    assert "Structured diagnostics derived from the attempted call and exposed schema only: " in content


def test_n1_plan_mirrors_pair_a_and_freezes_its_setting():
    plan = n1.n1_plan()
    assert plan["setting"] == "transient"
    assert plan["models"] == {"small": "qwen8b", "fallback": "qwen32b"}
    assert plan["planned_requests"] == {"development": {"small": 280, "fallback": 160},
                                        "evaluation": {"small": 1092, "fallback": 624}}
    assert plan["total_projected_seconds"] == pytest.approx(4887.28, abs=0.01)


def test_allocation_gate(tmp_path):
    plan = n1.n1_plan()
    assert n1.check_allocation(plan)["pending_registered_seconds"] == 0
    path = tmp_path / "allocation.json"
    run.write_evidence(path, {"modal_remaining_quota_seconds": 4000, "pending_registered_seconds": 0,
                              "availability_evidence": "fixture"})
    with pytest.raises(ValueError, match="N1 is dropped"):
        n1.check_allocation(plan, path)
    with pytest.raises(ValueError, match="Record the remaining"):
        n1.check_allocation(plan, tmp_path / "missing.json")


def write_call(directory, case_id):
    path = directory / "calls/initial" / f"{case_id}.json"
    run.write_evidence(path, {"binding": {"key": f"initial/{case_id}"}, "response": {}})
    return path


def test_shared_initials_are_copied_verified(tmp_path):
    source, output = tmp_path / "pair-a", tmp_path / "n1"
    write_call(source, "case1")
    n1.seed_shared_initials(source, output, ["case1"])
    assert (output / "calls/initial/case1.json").read_bytes() == (source / "calls/initial/case1.json").read_bytes()
    tampered = write_call(source, "case2")
    tampered.write_text("{}\n")
    with pytest.raises(ValueError, match="Checksum mismatch"):
        n1.seed_shared_initials(source, output, ["case2"])


def test_stripped_arm_record_keeps_only_stripped_requests(tmp_path):
    keys = ["initial/c1", "transient/small/c1/timeout/stripped/standard",
            "transient/small/c1/timeout/original/standard", "transient/continuation/c1/h/1-0"]
    ledger = SimpleNamespace(call_paths={})
    for key in keys:
        path = tmp_path / "calls" / f"{key}.json"
        run.write_evidence(path, {"key": key})
        ledger.call_paths[key] = path
    record = n1.stripped_arm_record(ledger, tmp_path, "transient", {"gate": [], "hybrid": []}, "development_complete")
    assert sorted(record["request_sha256s"]) == [
        "calls/initial/c1.json", "calls/transient/continuation/c1/h/1-0.json",
        "calls/transient/small/c1/timeout/stripped/standard.json"]


def test_n1_development_budget_stop_sends_nothing(tmp_path, monkeypatch):
    plan = n1.n1_plan()
    panel = run.read(n1.PANEL)
    ids = panel["split"]["frozen_development_case_ids"]
    cases = [SimpleNamespace(case_id=i) for i in ids]
    (tmp_path / n1.WHEEL_NAME).write_bytes(b"fixture")
    monkeypatch.setattr(n1, "load_panel", lambda *args: (panel, cases))
    serving = Mock()
    monkeypatch.setattr(n1, "serving", serving)
    source = tmp_path / "pair-a"
    for case_id in ids:
        write_call(source, case_id)
    limit = 1.25 * sum(plan["projected_seconds"]["development"].values())
    output = tmp_path / "n1/dev"
    result = n1.collect_n1("development", plan, tmp_path, output, source=source, image="fixture",
                           revision="fixture", commit=Mock(), verify_weights=Mock(),
                           started=n1.monotonic() - limit - 1)
    assert result["status"] == "budget_stop"
    assert sorted(p.name for p in (output / "calls/initial").glob("*.json")) == sorted(f"{i}.json" for i in ids)
    assert run.read(output / "manifest.json")["arm"] == "stripped"
    serving.assert_not_called()


def test_n1_evaluation_requires_frozen_cutoff(tmp_path, monkeypatch):
    panel = run.read(n1.PANEL)
    cases = [SimpleNamespace(case_id=i) for i in panel["split"]["frozen_evaluation_case_ids"]]
    (tmp_path / n1.WHEEL_NAME).write_bytes(b"fixture")
    monkeypatch.setattr(n1, "load_panel", lambda *args: (panel, cases))
    with pytest.raises(ValueError, match="requires the frozen stripped cutoff"):
        n1.collect_n1("evaluation", n1.n1_plan(), tmp_path, tmp_path / "n1/eval", source=tmp_path,
                      image="fixture", revision="fixture", commit=Mock(), verify_weights=Mock(), started=0)
