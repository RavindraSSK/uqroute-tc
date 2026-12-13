"""Amendment 11 runner: frozen plan, budget gate, replan request, scoring with a replan fallback."""

import json

import pytest

from tools.bfcl_recovery_v1 import run, simulator
from tools.bfcl_recovery_v1.experiment import first_messages, matched_random
from tools.bfcl_recovery_v1.simulator import RECOVERABLE, Case
from tools.modal_runner import amendment11 as a11
from tools.modal_runner.dev_records import validate_request_key


class ExampleAPI:
    def __init__(self):
        self.total = 0

    def change(self, amount, commit=True):
        if not isinstance(amount, int):
            return {"error": "amount must be an integer"}
        if commit:
            self.total += amount
        return {"total": self.total}


@pytest.fixture
def case(monkeypatch):
    def setup(self, task):
        self.schemas = task.schemas
        self.instances = {"ExampleAPI": ExampleAPI()}

    monkeypatch.setattr(simulator.Simulator, "__init__", setup)
    schema = {"name": "change", "parameters": {"type": "object", "properties": {
        "amount": {"type": "integer"}, "commit": {"type": "boolean"}}, "required": ["amount"],
        "additionalProperties": False}}
    turns = [[{"role": "user", "content": "Set total to three."}]]
    return Case("case_a", "group_a", turns, [["change(3)"]], {}, ["ExampleAPI"],
                {"change": ("ExampleAPI", schema)})


def reply(action, nll):
    call = {"name": action["tool_name"], "parameters": action["args"]} if action else None
    content = json.dumps(call) if call else "x"
    choice = {"finish_reason": "stop", "message": {"content": content},
              "logprobs": {"content": [{"bytes": list(content.encode()), "logprob": -nll}]}}
    return {"action": action, "nll": nll, "choice": choice, "seconds": 0.0}


def test_plan_reuses_pair_a_and_projects_one_replan_per_case():
    plan = a11.a11_plan()
    assert plan["models"] == {"small": "qwen8b", "fallback": "qwen32b"}
    assert plan["setting"] == "transient" and plan["faults"] == list(RECOVERABLE)
    assert set(plan["cutoff"]) == {"gate", "hybrid"}
    split = run.read(a11.PANEL)["split"]
    assert plan["planned_requests"]["evaluation"] == {
        "fallback": len(split["frozen_evaluation_case_ids"])}
    assert plan["planned_requests"]["development"] == {
        "fallback": len(split["frozen_development_case_ids"])}
    assert plan["total_projected_seconds"] > 0


def test_replan_key_is_a_valid_request_key():
    partitions = {"bfcl": ({"case_a"}, {"case_b"})}
    validate_request_key(a11.replan_key("case_a"), partitions, "development")
    with pytest.raises(ValueError):
        validate_request_key(a11.replan_key("case_b"), partitions, "development")


def test_allocation_gate(tmp_path):
    plan = a11.a11_plan()
    path = tmp_path / "allocation.json"
    run.write_evidence(path, {"modal_remaining_quota_seconds": 1,
                              "availability_evidence": "fixture"})
    with pytest.raises(ValueError, match="does not cover"):
        a11.check_allocation(plan, path)
    run.write_evidence(path, {"modal_remaining_quota_seconds": 10**6,
                              "availability_evidence": "fixture"})
    assert a11.check_allocation(plan, path)["modal_remaining_quota_seconds"] == 10**6
    with pytest.raises(ValueError, match="Record the remaining"):
        a11.check_allocation(plan, tmp_path / "missing.json")


def test_development_summary_must_pass(tmp_path):
    path = tmp_path / "run-summary.json"
    status = "stopped: more than half of the replan responses were unparsed"
    run.write_evidence(path, {"study": a11.STUDY, "split": "development", "status": status})
    with pytest.raises(ValueError, match="did not pass"):
        a11.check_dev_complete(path)


class Ledger:
    def __init__(self, answers):
        self.answers = answers
        self.keys = []

    def request(self, key, profile, messages, infer=None):
        self.keys.append((key, profile, messages))
        return self.answers(key)


def study_for(case, answers):
    panel = {"models_and_requests": {"profiles": {"small": "s", "fallback": "f"},
                                     "per_arm_development_optional_referral_fraction": 0.25},
             "design": {"bootstrap": {"seed": 42}}}
    return run.Development(panel, [case], Ledger(answers), {}, arms=(a11.ARM,),
                           faults=a11.FAULTS, terminal=False)


def test_replan_fallback_is_scored_in_every_fault(case):
    first = {"tool_name": "change", "args": {"amount": 3}}
    wrong = {"tool_name": "change", "args": {"amount": 4}}

    def answers(key):
        if key.startswith("initial/"):
            return reply(wrong, 0.1)  # a wrong first call
        if "/replan/" in key:
            return reply(first, 0.1)  # the fallback plans the step afresh and gets it right
        assert "/small/" in key
        return reply(wrong, 0.9)

    study = study_for(case, answers)
    initials = study.initials()
    small = study.candidates("transient", initials, "small")
    replans = {case.case_id: study.ask(a11.replan_key(case.case_id), "fallback",
                                       first_messages(case))}
    key, profile, messages = study.ledger.keys[-1]
    assert key == "transient/replan/case_a/fresh/original" and profile == "f"
    assert messages == first_messages(case)  # no small-model call, error or retry
    fallback = a11.replan_records(replans, small)
    cutoffs = {a11.ARM: {"gate": {"cutoff": 0.5}, "hybrid": {"cutoff": 0.5}}}
    rows, _ = study.score_frozen("transient", initials, small, fallback, cutoffs)
    matched_random(rows)
    assert [row["fault"] for row in rows] == list(RECOVERABLE)
    for row in rows:
        assert row["route"] == "optional"
        outcome = row["policies"]
        assert not outcome["small"]["success"] and outcome["fallback"]["success"]
        assert outcome["gate"]["success"] and outcome["oracle"]["success"]
        assert not outcome["repair"]["success"]  # re-sending the wrong first call fails
    check = a11.checks(replans, small, fallback)
    assert check["construction"]["valid"] and not check["stop"]
    assert check["replan"] == {"requests": 1, "unparsed": 0}


def test_unparsed_replans_trigger_the_registered_stop(case):
    small = {("case_a", "rate_limit", a11.ARM, "standard"): reply(None, 0.1)}
    replans = {"case_a": reply(None, 0.1)}
    assert a11.checks(replans, small, a11.replan_records(replans, small))["stop"]


def test_seed_small_retries_copies_only_existing_verified_calls(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    name = f"calls/transient/small/case_a/rate_limit/{a11.ARM}/standard.json"
    run.write_evidence(source / name, {"response": "saved"})
    assert a11.seed_small_retries(source, output, ["case_a"]) == 1
    assert run.read(output / name) == {"response": "saved"}
    assert a11.seed_small_retries(source, output, ["case_a"]) == 0
