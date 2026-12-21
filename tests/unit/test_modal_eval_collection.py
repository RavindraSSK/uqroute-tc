import shutil
import subprocess
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tools.bfcl_recovery_v1 import run
from tools.modal_runner import eval_collection, eval_plan
from tools.modal_runner.dev_budget import DevBudget
from tools.modal_runner.dev_records import EvalLedger
from tools.modal_runner.toolmisuse_dev import collect_fallback_evaluation, collect_small_evaluation

MESSAGES = [{"role": "user", "content": "Choose a tool"}]
CHOICE = {"finish_reason": "stop", "message": {"content": '{"name":"ping","parameters":{}}'}}
CHOICE["logprobs"] = {"content": [{"bytes": list(CHOICE["message"]["content"].encode()), "logprob": -0.25}]}
RESPONSE = {"choice": CHOICE, "action": {"tool_name": "ping", "args": {}}, "nll": 0.25}
PARTITIONS = {"bfcl": ({"eval1"}, {"dev1"}), "toolmisusebench": ({"eval2"}, {"dev2"})}


def eval_ledger(out):
    return EvalLedger(out, DevBudget(out / "gpu-budget.json", 100, lambda: None),
                      {"split": "evaluation"}, PARTITIONS)


def test_pair_a_binds_the_committed_frozen_cutoffs():
    plan = eval_plan.load_eval_pair("A")
    for arm in plan["arms"]:
        record = run.read(eval_plan.CUTOFFS / f"{arm}.json")
        assert plan["cutoffs"][arm] == {gate: value["cutoff"] for gate, value in record["cutoffs"].items()}
    assert plan["bfcl_setting"] == "transient"
    assert plan["freeze_tag"] == "freeze-cutoff-pair-a"
    split = run.read(run.ROOT / "config/bfcl_multiturn_panel_v1.json")["split"]
    assert len(split["frozen_evaluation_case_ids"]) == 78
    # Held-out allowance: 78 cases × per-case arm allowance + 78 shared initials + ToolMisuseBench.
    assert plan["eval_planned_requests"] == {"small": 2502, "fallback": 1368}
    assert plan["eval_server_starts"] == {"small": 2, "fallback": 1}


def test_missing_cutoff_blocks_evaluation(tmp_path):
    evidence = tmp_path / "amendment6"
    shutil.copytree(eval_plan.EVIDENCE, evidence)
    (evidence / "cutoff/A.BFCL.structured.json").unlink()
    with pytest.raises(ValueError, match="No frozen development cutoff"):
        eval_plan.load_eval_pair("A", evidence)


def test_cutoff_bound_to_other_development_run_is_refused(tmp_path):
    evidence = tmp_path / "amendment6"
    shutil.copytree(eval_plan.EVIDENCE, evidence)
    path = evidence / "cutoff/A.BFCL.original.json"
    record = run.read(path)
    record["source_arm_sha256"] = "0" * 64
    run.write_evidence(path, record)
    with pytest.raises(ValueError, match="does not match the committed development run"):
        eval_plan.load_eval_pair("A", evidence)


@pytest.mark.parametrize("key", [
    "initial/dev1", "transient/small/dev1/timeout/original/standard",
    "transient/continuation/dev1/context/1-0", "toolmisusebench/dev2/initial",
])
def test_evaluation_never_sends_development_case(tmp_path, key):
    infer = Mock()
    with pytest.raises(ValueError, match="development case ID was supplied to evaluation"):
        eval_ledger(tmp_path).request(key, "model", MESSAGES, infer)
    infer.assert_not_called()


def test_evaluation_ledger_resumes_without_resending(tmp_path):
    infer = Mock(return_value=RESPONSE)
    eval_ledger(tmp_path).request("initial/eval1", "model", MESSAGES, infer)
    restored = eval_ledger(tmp_path)
    assert restored.request("initial/eval1", "model", MESSAGES, infer) == RESPONSE
    assert restored.counts == {"reused": 1}
    infer.assert_called_once()


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


@pytest.fixture
def frozen_repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "docs/evidence/amendment6/cutoff").mkdir(parents=True)
    (repo / "docs/evidence/amendment6/dev/A").mkdir(parents=True)
    (repo / "docs/evidence/amendment6/cutoff/A.BFCL.original.json").write_text("{}\n")
    (repo / "docs/evidence/amendment6/dev/A/manifest.json").write_text("{}\n")
    git(repo, "init", "-q")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "add", ".")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "evidence")
    return repo


def test_freeze_tag_required_before_evaluation(frozen_repo):
    with pytest.raises(ValueError, match="freeze-cutoff-pair-a is missing"):
        eval_plan.verify_freeze("A", frozen_repo)
    git(frozen_repo, "tag", "freeze-cutoff-pair-a")
    head = git(frozen_repo, "rev-parse", "HEAD").stdout.strip()
    assert eval_plan.verify_freeze("A", frozen_repo) == head


def test_evidence_changed_after_freeze_is_refused(frozen_repo):
    git(frozen_repo, "tag", "freeze-cutoff-pair-a")
    cutoff = frozen_repo / "docs/evidence/amendment6/cutoff/A.BFCL.original.json"
    cutoff.write_text('{"cutoff": 1}\n')
    with pytest.raises(ValueError, match="Uncommitted changes"):
        eval_plan.verify_freeze("A", frozen_repo)
    git(frozen_repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "refit")
    with pytest.raises(ValueError, match="changed after freeze-cutoff-pair-a"):
        eval_plan.verify_freeze("A", frozen_repo)


def frozen_evaluation(setting="transient"):
    panel = run.read(eval_collection.PANEL)
    cases = [SimpleNamespace(case_id=i) for i in panel["split"]["frozen_evaluation_case_ids"]]
    return eval_collection.FrozenEvaluation(
        panel, cases, Mock(), {}, arms=("original",), setting=setting,
        cutoffs={"original": {"gate": 0.1, "hybrid": 0.2}},
    )


def test_frozen_evaluation_rejects_development_cases():
    panel = run.read(eval_collection.PANEL)
    cases = [SimpleNamespace(case_id=i) for i in panel["split"]["frozen_development_case_ids"]]
    with pytest.raises(ValueError, match="frozen held-out panel"):
        eval_collection.FrozenEvaluation(panel, cases, Mock(), {}, arms=("original",), setting="transient",
                                         cutoffs={"original": {"gate": 0.1}})


def test_frozen_evaluation_cannot_change_setting_or_cutoffs():
    evaluation = frozen_evaluation()
    with pytest.raises(ValueError, match="frozen in development"):
        evaluation.score("persistent", {}, {}, {})
    with pytest.raises(ValueError, match="changed during evaluation"):
        evaluation.score_frozen("transient", {}, {}, {}, {"original": {"gate": 0.5, "hybrid": 0.2}})


def test_server_order_is_small_fallback_continuation():
    events = []
    evaluation = SimpleNamespace(
        setting="transient",
        initials=lambda request: events.append("initials") or {},
        candidates=lambda setting, initials, role, request: events.append(role) or {},
        score=lambda setting, initials, small, fallback: (events.append("score") or ([], None)),
        secondary=lambda setting, initials, rows, request: events.append("continuation"),
    )
    study = SimpleNamespace(
        small_record=lambda task, call, cutoff: events.append("tmb-small") or {"task_id": task.task_id},
        fallback_record=lambda task, record, call: events.append("tmb-fallback") or {},
    )

    @contextmanager
    def serve(role, stage):
        events.append(f"start:{stage}")
        yield Mock()
        events.append(f"stop:{stage}")

    eval_collection.collect_phases(
        evaluation, serve, (study, [SimpleNamespace(task_id="eval2")], Mock(), {"small": {}, "fallback": {}}), 0.1)
    assert events == [
        "start:transient-small", "initials", "small", "tmb-small", "stop:transient-small",
        "start:transient-fallback", "fallback", "tmb-fallback", "stop:transient-fallback",
        "score", "start:transient-continuation", "continuation", "stop:transient-continuation",
    ]


def test_toolmisuse_evaluation_keys_and_cutoff(tmp_path):
    ledger = eval_ledger(tmp_path)
    task = SimpleNamespace(task_id="eval2")
    seen = []

    def small_record(task, call, cutoff):
        seen.append(cutoff)
        call(MESSAGES)
        call(MESSAGES + [{"role": "user", "content": "retry"}])
        return {"task_id": task.task_id}

    study = SimpleNamespace(small_record=small_record,
                            fallback_record=lambda task, record, call: call(MESSAGES) and {"ok": True})
    infer = Mock(return_value=RESPONSE)
    records = collect_small_evaluation(study, [task], ledger, "model", infer, 0.25)
    collect_fallback_evaluation(study, [task], records, ledger, "model", infer)
    assert seen == [0.25]
    assert sorted(p.relative_to(tmp_path / "calls").as_posix() for p in (tmp_path / "calls").rglob("*.json")) == [
        "toolmisusebench/eval2/fallback.json", "toolmisusebench/eval2/initial.json",
        "toolmisusebench/eval2/retry.json",
    ]
    with pytest.raises(ValueError, match="frozen numeric"):
        collect_small_evaluation(study, [task], ledger, "model", infer, None)

    def extra_calls(task, call, cutoff):
        for _ in range(3):
            call(MESSAGES)

    fresh = eval_ledger(tmp_path / "fresh")
    with pytest.raises(ValueError, match="Unexpected extra model call"):
        collect_small_evaluation(SimpleNamespace(small_record=extra_calls), [task], fresh, "model", infer, 0.25)


def test_evaluation_budget_stop_is_persisted_without_sending_request(tmp_path, monkeypatch):
    plan = eval_plan.load_eval_pair("A")
    panel = run.read(eval_collection.PANEL)
    cases = [SimpleNamespace(case_id=i) for i in panel["split"]["frozen_evaluation_case_ids"]]
    (tmp_path / eval_collection.WHEEL_NAME).write_bytes(b"fixture")
    monkeypatch.setattr(eval_collection, "load_panel", lambda *args: (panel, cases))
    serving = Mock()
    monkeypatch.setattr(eval_collection, "serving", serving)
    limit = 1.25 * sum(plan["eval_projected_seconds"].values())
    output = tmp_path / "eval/A"
    result = eval_collection.collect_evaluation(
        plan, tmp_path, output, image="fixture", revision="fixture", commit=Mock(),
        verify_weights=Mock(), started=eval_collection.monotonic() - limit - 1, freeze_commit="abc",
    )
    assert result["status"] == "budget_stop"
    assert result["saved_requests"] == 0
    assert result["budget_limit_seconds"] == pytest.approx(limit)
    assert result["freeze_commit"] == "abc"
    binding = run.read(output / "manifest.json")
    assert binding["split"] == "evaluation"
    assert binding["cutoffs"] == plan["cutoffs"]
    assert binding["case_ids"] == panel["split"]["frozen_evaluation_case_ids"]
    serving.assert_not_called()


def test_registered_scorer_receives_frozen_cutoff_values(monkeypatch):
    seen = []

    def recovery_results(case, initial, fault, setting, arm, pair, cutoffs, seed):
        seen.append((fault, arm, cutoffs))
        return {"fault": fault, "arm": arm, "exposed": False}

    monkeypatch.setattr(run, "recovery_results", recovery_results)
    evaluation = frozen_evaluation()
    initials = {case.case_id: {} for case in evaluation.cases}
    rows, _ = evaluation.score("transient", initials, {}, {})
    recovery = [cutoffs for fault, arm, cutoffs in seen if arm == "original"]
    assert recovery and all(cutoffs == {"gate": 0.1, "hybrid": 0.2} for cutoffs in recovery)
    assert {row["arm"] for row in rows} == {"original"}


def test_resume_after_runner_fix_keeps_saved_binding(tmp_path, monkeypatch):
    plan = eval_plan.load_eval_pair("A")
    panel = run.read(eval_collection.PANEL)
    cases = [SimpleNamespace(case_id=i) for i in panel["split"]["frozen_evaluation_case_ids"]]
    (tmp_path / eval_collection.WHEEL_NAME).write_bytes(b"fixture")
    monkeypatch.setattr(eval_collection, "load_panel", lambda *args: (panel, cases))
    monkeypatch.setattr(eval_collection, "serving", Mock())
    limit = 1.25 * sum(plan["eval_projected_seconds"].values())
    output = tmp_path / "eval/A"

    def attempt(revision):
        return eval_collection.collect_evaluation(
            plan, tmp_path, output, image="fixture", revision=revision, commit=Mock(),
            verify_weights=Mock(), started=eval_collection.monotonic() - limit - 1, freeze_commit="abc",
        )

    attempt("first")
    saved = run.read(output / "manifest.json")
    result = attempt("fixed")
    assert run.read(output / "manifest.json") == saved
    assert result["project_revision"] == "fixed"
    assert result["first_project_revision"] == "first"
    # Once a request is saved, any other binding change still refuses to mix runs.
    (output / "calls/initial").mkdir(parents=True)
    (output / "calls/initial/saved.json").write_text("{}\n")
    with pytest.raises(ValueError):
        eval_collection.collect_evaluation(
            plan, tmp_path, output, image="other-image", revision="fixed", commit=Mock(),
            verify_weights=Mock(), started=eval_collection.monotonic() - limit - 1, freeze_commit="abc",
        )


def test_pinned_wheel_check_accepts_windows_zipimport_paths():
    from tools.bfcl_recovery_v1.simulator import imported_from_wheel
    wheel = r"C:\Users\author\uqroute-tc\inputs\amendment6\bfcl_eval-2026.3.23-py3-none-any.whl"
    assert imported_from_wheel(wheel + r"\bfcl_eval\constants\executable_backend_config.py", wheel)
    assert imported_from_wheel("/vol/inputs/w.whl/bfcl_eval/x.py", "/vol/inputs/w.whl")
    assert not imported_from_wheel(r"C:\anaconda3\Lib\site-packages\bfcl_eval\x.py", wheel)


def test_replay_ignores_only_wall_clock_timings():
    saved = {"small": [{"first_only": {"success": True, "seconds": 0.41, "tool_calls": 2},
                        "retry": {"nll": 0.2, "seconds": 1.0}}],
             "policies": {"gated": {"successes": 86, "mean_measured_component_path_seconds": 0.83}}}
    rerun = {"small": [{"first_only": {"success": True, "seconds": 0.52, "tool_calls": 2},
                        "retry": {"nll": 0.2, "seconds": 1.0}}],
             "policies": {"gated": {"successes": 86, "mean_measured_component_path_seconds": 0.91}}}
    assert eval_collection.without_wall_clock(saved) == eval_collection.without_wall_clock(rerun)
    rerun["policies"]["gated"]["successes"] = 85
    assert eval_collection.without_wall_clock(saved) != eval_collection.without_wall_clock(rerun)
