from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tools.bfcl_recovery_v1 import run
from tools.modal_runner import app, dev_collection, dev_plan, fit_dev_cutoffs
from tools.modal_runner.dev_budget import CollectionStopped, DevBudget
from tools.modal_runner.dev_records import DevLedger
from tools.modal_runner.toolmisuse_dev import collect_original, toolmisuse_ids

MESSAGES = [{"role": "user", "content": "Choose a tool"}]
CHOICE = {"finish_reason": "stop", "message": {"content": '{"name":"ping","parameters":{}}'}}
CHOICE["logprobs"] = {"content": [{
    "bytes": list(CHOICE["message"]["content"].encode()), "logprob": -0.25,
}]}
RESPONSE = {"choice": CHOICE, "action": {"tool_name": "ping", "args": {}}, "nll": 0.25}
PARTITIONS = {"bfcl": ({"dev1"}, {"eval1"}), "toolmisusebench": ({"dev2"}, {"eval2"})}


def ledger(out, budget=None):
    if budget is None:
        budget = DevBudget(out / "gpu-budget.json", 100, lambda: None)
    return DevLedger(out, budget, {"split": "development"}, PARTITIONS)


@pytest.mark.parametrize("key", [
    "initial/eval1", "transient/small/eval1/timeout/original/standard",
    "transient/continuation/eval1/context/1-0", "toolmisusebench/eval2/initial",
])
def test_development_never_sends_held_out_case(tmp_path, key):
    infer = Mock()
    with pytest.raises(ValueError, match="held-out"):
        ledger(tmp_path).request(key, "model", MESSAGES, infer)
    infer.assert_not_called()


def test_resuming_does_not_resend_saved_requests(tmp_path):
    infer = Mock(return_value=RESPONSE)
    key = "initial/dev1"
    ledger(tmp_path).request(key, "model", MESSAGES, infer)
    path = tmp_path / "calls/initial/dev1.json"
    path.with_suffix(".json.sha256").unlink()
    restored = ledger(tmp_path)
    assert restored.request(key, "model", MESSAGES, infer) == RESPONSE
    assert restored.counts == {"reused": 1}
    assert run.read(path)["token_evidence"]["mean_token_nll"] == 0.25
    dev_plan.verified_digest(path)
    infer.assert_called_once()


def test_budget_stop_is_persisted_without_sending_request(tmp_path, monkeypatch):
    plan = dev_plan.load_pair("B")
    panel = run.read(dev_collection.PANEL)
    cases = [SimpleNamespace(case_id=i) for i in panel["split"]["frozen_development_case_ids"]]
    (tmp_path / dev_collection.WHEEL_NAME).write_bytes(b"fixture")
    monkeypatch.setattr(dev_collection, "load_dev", lambda *args: (panel, cases))
    output = tmp_path / "dev/B"
    dev_projection = sum(plan["dev_projected_seconds"].values())
    total_projection = sum(plan["projected_seconds"].values())
    assert dev_projection < total_projection
    # Under the previous guard this elapsed time would still permit inference.
    elapsed = 1.25 * (dev_projection + total_projection) / 2
    dev = lambda: dev_collection.collect_development(
        plan, tmp_path, output, image="fixture", revision="fixture", commit=Mock(),
        verify_weights=Mock(), started=dev_collection.monotonic() - elapsed,
    )
    infer = Mock()
    monkeypatch.setattr(dev_collection, "serving", infer)
    result = dev()
    assert result["status"] == "budget_stop"
    assert result["saved_requests"] == 0
    assert result["budget_limit_seconds"] == pytest.approx(1.25 * dev_projection)
    assert result["budget_limit_seconds"] < 1.25 * total_projection
    assert result["dev_projected_seconds"] == plan["dev_projected_seconds"]
    assert result["total_projected_seconds"] == plan["projected_seconds"]
    assert run.read(output / "gpu-budget.json")["status"] == "budget_stop"
    dev_plan.verified_digest(output / "gpu-budget.json")
    infer.assert_not_called()


@pytest.mark.parametrize(("pair", "small", "fallback", "seconds"), [
    ("A", 1260, 640, 4330.49),
    ("B", 580, 320, 5025.36),
])
def test_registered_dev_estimate_charges_each_possible_server_start(pair, small, fallback, seconds):
    plan = dev_plan.load_pair(pair)
    assert plan["dev_planned_requests"] == {"small": small, "fallback": fallback}
    assert plan["dev_server_starts"] == {"small": 4, "fallback": 2}
    assert sum(plan["dev_projected_seconds"].values()) == pytest.approx(seconds, abs=0.01)


def test_budget_resumes_cumulative_seconds(tmp_path):
    path = tmp_path / "budget.json"
    clock = Mock(return_value=300.0)
    commit = Mock()
    first = DevBudget(path, 400, commit, started=0.0, clock=clock)
    first.check()
    commit.assert_called_once()
    second = DevBudget(path, 400, commit, clock=clock)
    clock.return_value = 500.0
    with pytest.raises(CollectionStopped, match="budget_stop"):
        second.check()


def test_model_server_order_and_modal_request_options(tmp_path, monkeypatch):
    events = []

    @contextmanager
    def model_server(project, directory, phase, profile, generation, ranks, port, **kwargs):
        assert ranks == 1 and port == 8792 and kwargs["gpu"] == "A100-80GB"
        assert not events or events[-1][0] == "stop"
        role = "fallback" if "fallback" in phase else "small"
        events.append(("start", role))
        try:
            yield role
        finally:
            events.append(("stop", role))

    def request(endpoint, profile, messages, generation, *, request_options):
        assert request_options == {"chat_template_kwargs": {"enable_thinking": False}}
        assert generation["temperature"] == 0.01
        return RESPONSE

    monkeypatch.setattr(dev_collection, "model_server", model_server)
    monkeypatch.setattr(dev_collection, "recovery_request", request)
    monkeypatch.setattr(dev_collection, "saturation", lambda rows: {"original": {"denominator": 1, "trigger": False}})
    plan = dev_plan.load_pair("A")
    cutoffs = {"original": {"gate": {"cutoff": 1}, "hybrid": {"eligible": 0, "cutoff": None}}}

    def serve(role, phase):
        return dev_collection.serving(
            plan, role, phase, {"temperature": 0.01}, tmp_path, SimpleNamespace(check=lambda: None),
            lambda model: None,
        )

    dev = SimpleNamespace(
        ledger=SimpleNamespace(output=tmp_path, write=Mock()),
        initials=lambda infer: infer(MESSAGES),
        candidates=lambda setting, initials, role, infer: infer(MESSAGES),
        score=lambda *args: ([], cutoffs),
        secondary=lambda setting, initials, rows, infer: infer(MESSAGES),
        cutoff_inputs=lambda small: {},
    )
    result = dev_collection.collect_phases(dev, serve, None)
    assert result[:2] == ("transient", "development_complete")
    assert events == [("start", "small"), ("stop", "small"), ("start", "fallback"),
                      ("stop", "fallback"), ("start", "small"), ("stop", "small")]


@pytest.mark.parametrize(("kind", "error"), [
    ("checksum", "Checksum mismatch"), ("not_ready", "not ready"), ("profile", "differs"),
])
def test_manifest_refuses_invalid_plan(tmp_path, kind, error):
    plan = run.read(dev_plan.PREFLIGHT)
    path = tmp_path / "preflight.json"
    if kind == "not_ready":
        plan["ready_for_collection"] = False
    if kind == "profile":
        for arm in plan["arms"].values():
            arm["chosen_profile"]["small"]["profile"]["dtype"] = "bfloat16"
    run.write_evidence(path, plan)
    if kind == "checksum":
        path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match=error):
        dev_plan.load_pair("A", path)


def test_dev_cli_preflights_then_stages_weights(monkeypatch):
    trace = []
    monkeypatch.setattr(app.subprocess, "check_output", lambda *args, **kw: "fixture\n")
    monkeypatch.setattr(app, "download_weights", SimpleNamespace(remote=lambda name: trace.append(name)))
    monkeypatch.setattr(app, "dev", SimpleNamespace(remote=lambda pair, revision: trace.append((pair, revision))))
    app.main(step="dev", pair="B")
    assert trace == ["llama8b", "gemma27b", ("B", "fixture")]


def test_toolmisuse_original_uses_only_frozen_development_retry():
    dev, held_out = toolmisuse_ids()
    assert len(dev) == 60 and len(held_out) == 120 and not (dev & held_out)
    task = SimpleNamespace(task_id="dev2")
    study = SimpleNamespace(first_messages=lambda task: MESSAGES,
                            execute=lambda task, action: {"first_result": {"error": "transient"}},
                            retry_context=lambda *args: MESSAGES)
    sink = Mock()
    sink.request.return_value = RESPONSE
    assert collect_original(study, [task], sink, {"model_id": "model"}, None) == [RESPONSE]
    assert [call.args[0] for call in sink.request.call_args_list] == [
        "toolmisusebench/dev2/initial", "toolmisusebench/dev2/retry",
    ]


def test_tiny_development_cutoff_is_deterministic_and_keeps_ties():
    rows = [{"action": {"tool_name": "x"}, "nll": score} for score in [0.1, 0.2, 0.3, 0.3]]
    record = {"split": "development", "decision": "development_complete",
              "cutoff_inputs": {"gate": rows}}
    first = fit_dev_cutoffs.arm_cutoffs(record)
    rows.reverse()
    assert fit_dev_cutoffs.arm_cutoffs(record) == first
    assert first["gate"]["cutoff"] == 0.3
    assert first["gate"]["optional_target"] == 1
    assert first["gate"]["optional_realized"] == 0
    with pytest.raises(ValueError, match="development"):
        fit_dev_cutoffs.arm_cutoffs(record | {"split": "evaluation"})


@pytest.mark.parametrize("saved_kind", [None, "calls", "infrastructure_failures"])
def test_development_rebinding_preserves_prior_attempt(tmp_path, monkeypatch, saved_kind):
    plan = dev_plan.load_pair("B")
    panel = run.read(dev_collection.PANEL)
    cases = [SimpleNamespace(case_id=i) for i in panel["split"]["frozen_development_case_ids"]]
    (tmp_path / dev_collection.WHEEL_NAME).write_bytes(b"fixture")
    monkeypatch.setattr(dev_collection, "load_dev", lambda *args: (panel, cases))
    monkeypatch.setattr(dev_collection.run, "preflight", Mock())
    monkeypatch.setattr(dev_collection.smoke, "check_runtime", lambda *args: [])
    monkeypatch.setattr(dev_collection.smoke, "runtime_versions", lambda: {"vllm": "0.30.0"})
    git = Mock(return_value="git version 2.43.0\n")
    monkeypatch.setattr(dev_collection, "check_output", git)
    collect_phases = Mock(return_value=("transient", "stop_no_exposure", {"original": {}}, None))
    monkeypatch.setattr(dev_collection, "collect_phases", collect_phases)

    output = tmp_path / "dev/B"
    previous = output.with_name("B.attempt1")
    previous.mkdir(parents=True)
    old_binding = {"split": "development", "project_revision": "old", "image": "pinned"}
    run.write_evidence(output / "manifest.json", old_binding)
    run.write_evidence(output / "gpu-budget.json", {"cumulative_gpu_seconds": 99999})
    run.write_evidence(output / "run-summary.json", {"status": "failed"})
    (output / "calls/initial").mkdir(parents=True)
    if saved_kind is not None:
        run.write_evidence(output / saved_kind / "initial/dev1.json", {"record": "preserve"})

    def collect():
        return dev_collection.collect_development(
            plan, tmp_path, output, image="pinned", revision="new", commit=Mock(),
            verify_weights=Mock(), started=dev_collection.monotonic(),
        )

    if saved_kind is None:
        result = collect()
        archived = output.with_name("B.attempt2")
        assert run.read(archived / "manifest.json") == old_binding
        assert run.read(archived / "run-summary.json") == {"status": "failed"}
        assert run.read(archived / "gpu-budget.json")["cumulative_gpu_seconds"] == 99999
        dev_plan.verified_digest(archived / "manifest.json")
        assert run.read(output / "manifest.json")["project_revision"] == "new"
        assert result["gpu_seconds_cumulative"] < result["budget_limit_seconds"]
        assert result["software"]["git"] == "git version 2.43.0"
        git.assert_called_once_with(["git", "--version"], text=True)
    else:
        with pytest.raises(ValueError, match="bound to a different code revision or panel"):
            collect()
        assert not output.with_name("B.attempt2").exists()
        assert run.read(output / "manifest.json") == old_binding
        assert run.read(output / saved_kind / "initial/dev1.json") == {"record": "preserve"}
        collect_phases.assert_not_called()
        git.assert_not_called()
