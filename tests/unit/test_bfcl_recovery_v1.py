"""Scripted model replies verify the recovery runner without an inference server."""

from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from tools.bfcl_recovery_v1 import client, experiment, simulator
from tools.bfcl_recovery_v1.experiment import (
    ARMS, POLICIES, fit_cutoff, gate_route, matched_random, recovery_results, request_history, saturation,
)
from tools.bfcl_recovery_v1.run import PANEL_SHA, ROOT, Development, Ledger, archive, main
from tools.bfcl_recovery_v1.simulator import Case, RECOVERABLE, TERMINAL, inject, matches_turn, reference_turn


class ExampleAPI:
    def __init__(self):
        self.total = 0

    def change(self, amount, commit=True):
        if not isinstance(amount, int):
            return {"error": "amount must be an integer"}
        if commit:
            self.total += amount
        return {"total": self.total}

    def wrong(self):
        self.total = -1
        return {"total": -1}

    def same_result_wrong_state(self):
        self.total = 999
        return {"total": 3}


def choose(amount, **kwargs):
    return {"tool_name": "change", "args": {"amount": amount, **kwargs}}


def reply(action, nll=0.1):
    content = (json.dumps({"name": action["tool_name"], "parameters": action["args"]})
               if action is not None else "unparsed")
    token = {"bytes": list(content.encode()), "logprob": -nll} if nll is not None else None
    choice = {"finish_reason": "stop", "message": {"content": content},
              "logprobs": {"content": [token]} if token is not None else None}
    return {"action": action, "nll": nll, "choice": choice, "seconds": 0.0}


@pytest.fixture
def case(monkeypatch):
    def setup(self, task):
        self.schemas = task.schemas
        self.instances = {"ExampleAPI": ExampleAPI()}

    monkeypatch.setattr(simulator.Simulator, "__init__", setup)
    schema = {"name": "change", "parameters": {"type": "object", "properties": {
        "amount": {"type": "integer"}, "commit": {"type": "boolean"}}, "required": ["amount"],
        "additionalProperties": False}}
    schemas = {"change": ("ExampleAPI", schema)}
    schemas.update({name: ("ExampleAPI", {"name": name, "parameters": {}})
                    for name in ("wrong", "same_result_wrong_state")})
    turns = [[{"role": "user", "content": "Set total to three."}], [{"role": "user", "content": "Add two."}]]
    return Case("case_a", "group_a", turns, [["change(3)"], ["change(2)"]], {}, ["ExampleAPI"], schemas)


@pytest.mark.parametrize("fault", (*RECOVERABLE, TERMINAL))
def test_fault_fires_before_mutation_and_recovers_at_most_once_for_standard_policy(case, fault):
    episode = inject(case, choose(3), fault, 42, "transient")
    assert episode.simulator.same_state(simulator.Simulator(case))
    assert episode.error["code"]
    assert episode.error == inject(case, choose(3), fault, 42, "transient").error
    if fault == TERMINAL:
        with pytest.raises(ValueError, match="terminal"):
            episode.recover(choose(3))
        assert episode.tool_attempts == 0
    else:
        assert episode.recover(choose(3)) == {"result": {"total": 3}}
        assert episode.tool_attempts == 1


def test_checker_uses_results_and_state(case):
    reference = simulator.Simulator(case)
    expected = reference_turn(reference, case.references[0])
    for action, success in ((choose(3), True), (choose(1), False),
                            ({"tool_name": "same_result_wrong_state", "args": {}}, False),
                            ({"tool_name": "__init__", "args": {}}, False)):
        test_sim = simulator.Simulator(case)
        actual = test_sim.execute(action)
        assert matches_turn(test_sim, reference, [actual], expected) is success
    assert inject(case, None, "schema_drift", 42, "transient") is None
    assert inject(case, {"tool_name": "__init__", "args": {}}, "schema_drift", 42, "transient") is None


@pytest.mark.parametrize("variation", [0, 1, 2])
def test_three_schema_repairs(case, variation):
    effective, code, details, field = simulator.schema_fixture(choose(3), variation)
    episode = simulator.Episode(simulator.Simulator(case), choose(3), "schema_drift", "persistent",
                               {"code": code, "details": details}, effective, field)
    assert "error" in episode.recover(effective)
    corrected = experiment.repair_action(episode)
    assert corrected == choose(3)
    assert episode.recover(corrected) == {"result": {"total": 3}}


@pytest.mark.parametrize("nll,route", [(0.1, "small"), (0.7, "optional"), (None, "mandatory")])
def test_every_policy_and_live_second_attempt(case, nll, route):
    initial = reply(choose(3))
    normal = request_history(case, initial, "timeout", "persistent", "original", False, 42)
    hybrid = request_history(case, initial, "timeout", "persistent", "original", True, 42)
    assert len(hybrid) == len(normal) + 2
    assert normal[-1]["content"] == hybrid[-1]["content"]
    candidates = {"small": reply(choose(3), nll), "fallback": reply(choose(3, commit=True)),
                  "hybrid_small": reply(choose(3), 0.1), "hybrid_fallback": reply(choose(9))}
    arguments = (case, initial, "timeout", "persistent", "original", candidates, {"gate": 0.1, "hybrid": 0.1}, 42)
    row = recovery_results(*arguments)
    assert row == recovery_results(*arguments)
    probe = deepcopy(row)
    probe["route"] = "optional" if route == "small" else "small"
    matched_random([row, probe])
    policies = row["policies"]
    assert set(policies) == set(POLICIES)
    assert row["route"] == route
    assert not policies["small"]["success"]
    assert policies["fallback"]["success"]
    assert policies["gate"]["success"] is (route != "small")
    assert not policies["repair"]["success"]
    assert policies["hybrid"]["success"] and policies["hybrid"]["tool_attempts"] == 2
    assert policies["oracle"]["success"]
    assert policies["matched_random"]["fallback_probability"] + probe["policies"]["matched_random"]["fallback_probability"] == 1


def test_cutoff_matching_ties_and_saturation():
    candidates = [reply(choose(3), nll) for nll in (0.1, 0.1, 0.2, 0.2, None)]
    cut = fit_cutoff(candidates, 0.25)
    assert (cut["cutoff"], cut["optional_target"], cut["optional_realized"], cut["mandatory"]) == (0.2, 1, 0, 1)
    assert gate_route(candidates[3], cut["cutoff"]) == "small"
    rows = [{"arm": "original", "fault": "timeout", "exposed": True,
             "policies": {"repair": {"success": i < 9}, "oracle": {"success": False}}} for i in range(10)]
    assert saturation(rows)["original"]["trigger"]
    rows[8]["policies"]["repair"]["success"] = False
    assert not saturation(rows)["original"]["trigger"]


def test_archive_and_checkpoint_avoid_repeat_requests(tmp_path):
    binding = {"split": "development"}
    out = tmp_path / "out"
    destination = tmp_path / "download"
    ledger = Ledger(out, lambda directory: archive(directory, destination), binding)
    assert ledger.request("stage/task", "small", [], lambda _: reply(choose(3)))["action"] == choose(3)
    restored = Ledger(out, lambda _: None, binding)
    assert restored.request("stage/task", "small", [])["action"] == choose(3)
    with pytest.raises(ValueError, match="inputs differ"):
        restored.request("stage/task", "small", [{"content": "different"}])
    saved = archive(out, destination)
    sha = simulator.digest(saved.read_bytes())
    assert saved.with_suffix(".zip.sha256").read_text() == f"{sha}  {saved.name}\n"


def test_frozen_client_defaults_match_toolmisusebench_notebook():
    import ast
    import inspect

    notebook = json.loads((ROOT / "notebooks/UQRoute_TC_Main_Experiments_Kaggle.ipynb").read_text())
    for cell in notebook["cells"]:
        raw = "".join(cell["source"])
        if "SOURCES = {" in raw:
            assignment = next(node for node in ast.parse(raw).body if isinstance(node, ast.Assign)
                              and any(isinstance(target, ast.Name) and target.id == "SOURCES" for target in node.targets))
            source = ast.literal_eval(assignment.value)["study.py"]
            break
    expected = {node.name: ast.get_source_segment(source, node) for node in ast.parse(source).body
                if isinstance(node, ast.FunctionDef)}
    assert inspect.getsource(client.tool_action).strip() == expected["tool_action"]
    request_source = inspect.getsource(client.model_request).replace(
        ", *, request_options=None", "",
    ).replace("        **(request_options or {}),\n", "")
    assert request_source.strip() == expected["model_request"]
    server_source = inspect.getsource(client.model_server).removeprefix("@contextmanager\n")
    server_source = server_source.replace(
        ', *,\n                 gpu="T4", budget_check=None', "",
    ).replace("launch_args(profile, generation, gpu, ranks)",
              'launch_args(profile, generation, "T4", ranks)').replace(
        '    if gpu == "A100-80GB":\n        command.extend(("--tensor-parallel-size", "1"))\n', "",
    ).replace("                if budget_check is not None:\n                    budget_check()\n", "")
    assert server_source.strip() == expected["model_server"]


def test_pinned_panel_full_fake_collection_and_replay(tmp_path, monkeypatch):
    wheel = os.environ.get("BFCL_DEV_WHEEL")
    if wheel is None:
        pytest.skip("Set BFCL_DEV_WHEEL to run the pinned wheel CPU integration test.")
    manifest = ROOT / "config/bfcl_multiturn_panel_v1.json"
    panel, cases = simulator.load_dev(manifest, Path(wheel), PANEL_SHA)
    assert len(cases) == 20
    assert [case.case_id for case in cases] == panel["split"]["frozen_development_case_ids"]
    context = {}

    def fake_ask(self, key, role, messages, infer=None):
        case_id = next(part for part in key.split("/") if part.startswith("multi_turn_base_"))
        case = next(case for case in self.cases if case.case_id == case_id)
        action = simulator.reference_action(simulator.Simulator(case), case.references[0][0])
        if "/continuation/" in key:
            step = key.split("/")[-1]
            if step == "1-0":
                context[key.rsplit("/", 1)[0]] = simulator.Simulator(case)
                reference_turn(context[key.rsplit("/", 1)[0]], case.references[0])
            turn, index = map(int, step.split("-"))
            state = context[key.rsplit("/", 1)[0]]
            action = simulator.reference_action(state, case.references[turn][index])
            state.execute(action)
        payload = reply(action, (int(case_id.rsplit("_", 1)[1]) % 13) / 10)
        return self.ledger.request(key, self.profiles[role]["model_id"], messages, (lambda _: payload) if infer else None)

    from contextlib import nullcontext
    from tools.bfcl_recovery_v1 import run

    monkeypatch.setattr(run, "check_runtime", lambda: None)
    monkeypatch.setattr(Development, "model", lambda *args: nullcontext(True))
    monkeypatch.setattr(Development, "ask", fake_ask)
    monkeypatch.setattr(run, "BATCH", 5000)
    arguments = ["bfcl-development", "--wheel", wheel, "--out", str(tmp_path / "run"),
                 "--archive-dir", str(tmp_path / "archive"), "--mode"]
    monkeypatch.setattr("sys.argv", [*arguments, "collect"])
    main()
    decision = json.loads((tmp_path / "run" / "decision.json").read_text())
    assert decision["settings"]["transient"]["saturation"]["original"]["denominator"] == 80
    assert decision["settings"]["transient"]["saturation"]["original"]["trigger"]
    assert "persistent" in decision["settings"] and not decision["evaluation_executed"]
    context.clear()
    monkeypatch.setattr("sys.argv", [*arguments, "replay"])
    main()


def test_evaluation_fake_collection_and_replay(tmp_path, monkeypatch):
    wheel = os.environ.get("BFCL_DEV_WHEEL")
    if wheel is None:
        pytest.skip("Set BFCL_DEV_WHEEL to run the pinned wheel CPU integration test.")
    manifest = ROOT / "config/bfcl_multiturn_panel_v1.json"
    panel, cases = simulator.load_panel(manifest, Path(wheel), PANEL_SHA, "evaluation")
    assert len(cases) == 78
    assert [case.case_id for case in cases] == panel["split"]["frozen_evaluation_case_ids"]
    assert not set(c.case_id for c in cases) & set(panel["split"]["frozen_development_case_ids"])
    context = {}

    def fake_ask(self, key, role, messages, infer=None):
        case_id = next(part for part in key.split("/") if part.startswith("multi_turn_base_"))
        case = next(case for case in self.cases if case.case_id == case_id)
        action = simulator.reference_action(simulator.Simulator(case), case.references[0][0])
        if "/continuation/" in key:
            step = key.split("/")[-1]
            if step == "1-0":
                context[key.rsplit("/", 1)[0]] = simulator.Simulator(case)
                reference_turn(context[key.rsplit("/", 1)[0]], case.references[0])
            turn, index = map(int, step.split("-"))
            state = context[key.rsplit("/", 1)[0]]
            action = simulator.reference_action(state, case.references[turn][index])
            state.execute(action)
        payload = reply(action, (int(case_id.rsplit("_", 1)[1]) % 13) / 10)
        return self.ledger.request(key, self.profiles[role]["model_id"], messages, (lambda _: payload) if infer else None)

    from contextlib import nullcontext
    from tools.bfcl_recovery_v1 import run, evaluate
    monkeypatch.setattr(run, "fit_cutoff", lambda *a: pytest.fail("Evaluation attempted refit"))

    monkeypatch.setattr(run, "check_runtime", lambda: None)
    monkeypatch.setattr(Development, "model", lambda *args: nullcontext(True))
    monkeypatch.setattr(Development, "ask", fake_ask)
    monkeypatch.setattr(run, "BATCH", 5000)
    arguments = ["bfcl-development", "--wheel", wheel, "--out", str(tmp_path / "run"),
                 "--archive-dir", str(tmp_path / "archive"), "--mode"]
    monkeypatch.setattr("sys.argv", [*arguments, "collect"])
    evaluate.main()
    decision = json.loads((tmp_path / "run" / "decision.json").read_text())
    assert decision["evaluation_executed"]
    rows = json.loads((tmp_path / "run" / "transient-rows.json").read_text())
    assert sum(r["fault"] != TERMINAL for r in rows) == 624
    assert sum(r["fault"] == TERMINAL for r in rows) == 156
    summary = json.loads((tmp_path / "run" / "transient-summary.json").read_text())
    assert summary["cutoffs"] == evaluate.frozen(panel, ROOT / "docs/evidence/bfcl_development_v1.json")
    assert all(set(r["policies"]) == set(POLICIES) for r in rows if r["fault"] != TERMINAL)
    context.clear()
    monkeypatch.setattr("sys.argv", [*arguments, "replay"])
    evaluate.main()


def test_evaluation_evidence_tamper_and_exact_math(tmp_path):
    from tools.bfcl_recovery_v1 import evaluate
    from mpmath import mp, mpf
    panel = json.loads((ROOT / 'config/bfcl_multiturn_panel_v1.json').read_text())
    source = ROOT / 'docs/evidence/bfcl_development_v1.json'
    evidence = json.loads(source.read_text())
    evidence['cutoffs']['original']['gate']['cutoff'] += 0.1
    changed = tmp_path / 'changed.json'
    changed.write_text(json.dumps(evidence))
    with pytest.raises(ValueError, match='evidence changed'):
        evaluate.frozen(panel, changed)
    with mp.workdps(2):
        value = mpf('1.3')
        exact = simulator.normalize_result(value)
    with mp.workdps(50):
        assert simulator.normalize_result(value) == exact
        assert simulator.normalize_result(mpf('1.3')) != exact


@pytest.mark.parametrize("setting", simulator.PHASES)
def test_interface_change_rejects_every_resend_and_accepts_the_renamed_call(case, setting):
    episode = inject(case, choose(3), simulator.CHANGED, 42, setting)
    assert episode.error["code"] == "interface_changed"
    assert episode.error["details"]["rejected_argument"] == "amount"
    updated = episode.error["details"]["updated_schema"]["parameters"]
    assert "amount_v2" in updated["properties"] and updated["required"] == ["amount_v2"]
    # The schema in the prompt is untouched.
    assert case.schemas["change"][1]["parameters"]["required"] == ["amount"]
    for _ in range(3):
        assert episode.recover(choose(3)) == {"error": episode.error}
    assert episode.simulator.same_state(simulator.Simulator(case))
    renamed = {"tool_name": "change", "args": {"amount_v2": 3}}
    assert episode.recover(renamed) == {"result": {"total": 3}}
    assert episode.tool_attempts == 4


def test_interface_change_repair_uses_visible_schemas_only(case):
    episode = inject(case, choose(3, commit=True), simulator.CHANGED, 42, "transient")
    field = episode.error["details"]["rejected_argument"]
    repaired = experiment.repair_action(episode)
    assert field not in repaired["args"] and field + "_v2" in repaired["args"]
    assert "error" not in episode.recover(repaired)


def test_interface_change_needs_an_argument_and_stays_out_of_registered_faults(case):
    no_args = {"tool_name": "wrong", "args": {}}
    assert inject(case, no_args, simulator.CHANGED, 42, "transient") is None
    assert simulator.CHANGED not in RECOVERABLE


@pytest.mark.parametrize("setting", simulator.PHASES)
def test_unstated_interface_change_hides_the_argument_and_the_mapping(case, setting):
    episode = inject(case, choose(3), simulator.UNSTATED, 42, setting)
    details = episode.error["details"]
    assert "rejected_argument" not in details
    renamed = episode.renamed
    assert renamed.startswith("arg_") and "amount" not in renamed
    assert "amount" not in json.dumps(episode.error)  # the old name appears nowhere in the error
    assert renamed in details["updated_schema"]["parameters"]["properties"]
    for _ in range(3):
        assert episode.recover(choose(3)) == {"error": episode.error}
    assert episode.recover({"tool_name": "change", "args": {renamed: 3}}) == {
        "result": {"total": 3}}


def test_unstated_repair_diffs_the_visible_schemas(case):
    episode = inject(case, choose(3, commit=True), simulator.UNSTATED, 42, "transient")
    repaired = experiment.repair_action(episode)
    assert episode.renamed in repaired["args"] and episode.stale_field not in repaired["args"]
    assert "error" not in episode.recover(repaired)
    assert simulator.UNSTATED not in RECOVERABLE
