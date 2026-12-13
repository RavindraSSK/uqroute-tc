"""Amendment 10 runner: frozen plan, budget gate, construction check, scoring of the new fault."""

import json

import pytest

from tools.bfcl_recovery_v1 import run, simulator
from tools.bfcl_recovery_v1.experiment import matched_random
from tools.bfcl_recovery_v1.simulator import RECOVERABLE, UNSTATED, Case
from tools.modal_runner import amendment10 as a9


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


def test_plan_reuses_pair_a_and_does_not_refit():
    plan = a9.a10_plan()
    assert plan["models"] == {"small": "qwen8b", "fallback": "qwen32b"}
    assert plan["fault"] == UNSTATED and plan["setting"] == "transient"
    assert set(plan["cutoff"]) == {"gate", "hybrid"}
    split = run.read(a9.PANEL)["split"]
    assert plan["planned_requests"]["evaluation"]["small"] == 2 * len(
        split["frozen_evaluation_case_ids"])


def test_allocation_gate(tmp_path):
    plan = a9.a10_plan()
    path = tmp_path / "allocation.json"
    run.write_evidence(path, {"modal_remaining_quota_seconds": 100,
                              "availability_evidence": "fixture"})
    with pytest.raises(ValueError, match="does not cover"):
        a9.check_allocation(plan, path)
    run.write_evidence(path, {"modal_remaining_quota_seconds": 10**6,
                              "availability_evidence": "fixture"})
    assert a9.check_allocation(plan, path)["modal_remaining_quota_seconds"] == 10**6
    with pytest.raises(ValueError, match="Record the remaining"):
        a9.check_allocation(plan, tmp_path / "missing.json")


def test_development_summary_must_pass(tmp_path):
    path = tmp_path / "run-summary.json"
    run.write_evidence(path, {"study": a9.STUDY, "split": "development",
                              "status": "stopped: more than half of the retries were unparsed"})
    with pytest.raises(ValueError, match="did not pass"):
        a9.check_dev_complete(path)


class Ledger:
    def __init__(self, answers):
        self.answers = answers

    def request(self, key, profile, messages, infer=None):
        return self.answers(key)


def study_for(case, answers):
    panel = {"models_and_requests": {"profiles": {"small": "s", "fallback": "f"},
                                     "per_arm_development_optional_referral_fraction": 0.25},
             "design": {"bootstrap": {"seed": 42}}}
    return run.Development(panel, [case], Ledger(answers), {}, arms=(a9.ARM,), faults=(UNSTATED,),
                           terminal=False)


def test_scoring_the_new_fault_end_to_end(case):
    first = {"tool_name": "change", "args": {"amount": 3}}
    from tools.bfcl_recovery_v1.simulator import digest
    renamed = {"tool_name": "change", "args": {"arg_" + digest(b"change:amount")[:6]: 3}}

    def answers(key):
        if key.startswith("initial/"):
            return reply(first, 0.1)
        assert f"/{UNSTATED}/{a9.ARM}/" in key  # only the new fault's retries are requested
        return reply(first, 0.9) if "/small/" in key else reply(renamed, 0.2)

    study = study_for(case, answers)
    initials = study.initials()
    small = study.candidates("transient", initials, "small")
    fallback = study.candidates("transient", initials, "fallback")
    assert {key[3] for key in small} == {"standard"}  # repair succeeds, so no repair + gate retry
    cutoffs = {a9.ARM: {"gate": {"cutoff": 0.5}, "hybrid": {"cutoff": 0.5}}}
    rows, _ = study.score_frozen("transient", initials, small, fallback, cutoffs)
    matched_random(rows)
    (row,) = rows
    assert row["fault"] == UNSTATED and row["route"] == "optional"
    outcome = {name: value["success"] for name, value in row["policies"].items()}
    assert outcome == {"small": False, "fallback": True, "gate": True, "repair": True,
                       "hybrid": True, "oracle": True, "matched_random": 1.0}
    check = a9.checks([case], initials, small, fallback, "transient", 42)
    assert check["exposed"] == 1 and check["construction"]["valid"]
    assert check["unparsed"]["small"] == {"retries": 1, "unparsed": 0} and not check["stop"]


def test_unparsed_retries_trigger_the_registered_stop(case):
    first = {"tool_name": "change", "args": {"amount": 3}}
    study = study_for(case, lambda key: reply(first, 0.1) if key.startswith("initial/")
                      else reply(None, 0.1))
    initials = study.initials()
    small = study.candidates("transient", initials, "small")
    fallback = study.candidates("transient", initials, "fallback")
    assert a9.checks([case], initials, small, fallback, "transient", 42)["stop"]


def test_registered_faults_are_untouched():
    assert UNSTATED not in RECOVERABLE
    assert run.Development.__init__.__kwdefaults__["faults"] == RECOVERABLE
