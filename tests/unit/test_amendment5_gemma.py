import json
from argparse import Namespace
from contextlib import nullcontext
from copy import deepcopy
from io import BytesIO
from types import SimpleNamespace
from urllib.error import URLError

import pytest

from tools.bfcl_recovery_v1 import amendment2_manifest as manifest
from tools.bfcl_recovery_v1 import amendment2_smoke as smoke
from tools.bfcl_recovery_v1 import client, run
from tools.bfcl_recovery_v1.messages import merge_consecutive_roles
from tools.modal_runner import app as runner

MESSAGES = [
    {"role": "system", "content": "system instructions"},
    {"role": "user", "content": "first turn"},
    {"role": "assistant", "content": "tool call"},
    {"role": "user", "content": "Tool result: 1"},
    {"role": "user", "content": "next turn"},
]
CHOICE = {"message": {"content": "done"}, "finish_reason": "stop"}


def test_merge_consecutive_roles_preserves_content_and_input():
    original = MESSAGES + [dict(role="user", content="details"),
                           dict(role="assistant", content="answer"),
                           dict(role="assistant", content="correction")]
    snapshot = deepcopy(original)
    merged = merge_consecutive_roles(original)
    assert merged[:3] == original[:3]
    assert merged[3:] == [
        {"role": "user", "content": "Tool result: 1\n\nnext turn\n\ndetails"},
        {"role": "assistant", "content": "answer\n\ncorrection"},
    ]
    assert [row["role"] for row in merged[1:]] == ["user", "assistant", "user", "assistant"]
    assert merge_consecutive_roles(merged) == merged
    assert original == snapshot
    assert all(message is not source for message in merged for source in original)


@pytest.mark.parametrize("model", smoke.MODELS)
def test_collection_payload_and_checkpoint(model, tmp_path, monkeypatch):
    profile = smoke.profile_for(model, smoke.MODAL_GPU)
    is_gemma = model in {"gemma27b", "gemma12b"}
    assert profile.get("merge_consecutive_roles", False) is is_gemma
    assert ("merge_consecutive_roles" in profile) is is_gemma
    sent = []

    def urlopen(request, timeout):
        sent.append(request.data)
        return BytesIO(json.dumps({"choices": [CHOICE]}).encode())

    monkeypatch.setattr(client, "urlopen", urlopen)
    monkeypatch.setattr(run, "model_server", lambda *args: nullcontext("http://localhost/v1"))
    generation = {"temperature": 0.01}
    client.model_request("http://localhost/v1", profile, MESSAGES, generation)
    legacy = sent.pop()
    ledger = run.Ledger(tmp_path, lambda _: None, {"split": "test"})
    panel = {"models_and_requests": {"profiles": {"fallback": profile},
                                    "per_arm_development_optional_referral_fraction": 0.25},
             "design": {"bootstrap": {"seed": 42}}}
    dev = run.Development(panel, [], ledger, generation)
    with dev.model("fallback", "test") as request:
        dev.ask("test/candidate", "fallback", MESSAGES, request)
    saved = run.read(tmp_path / "calls/test/candidate.json")
    original_hash = smoke.digest(smoke.canonical(MESSAGES).encode())
    assert saved["messages"] == MESSAGES
    if is_gemma:
        expected = [*MESSAGES[:3], {"role": "user", "content": "Tool result: 1\n\nnext turn"}]
        assert json.loads(sent[0]) == json.loads(legacy) | {"messages": expected}
        assert saved["binding"]["prompt_sha256"] == original_hash
        assert saved["binding"]["merged_prompt_sha256"] == smoke.digest(smoke.canonical(expected).encode())
    else:
        assert sent == [legacy]
        assert saved["binding"] == {
            "key": "test/candidate", "model": profile["model_id"], "messages_sha256": original_hash,
        }
    assert dev.ask("test/candidate", "fallback", MESSAGES) == saved["response"]


def test_gemma_smoke_formats_tokenize_and_completion(tmp_path, monkeypatch):
    catalog = {"bfcl": [{"case_id": "test", "prompt_id": "test", "messages": MESSAGES}]}
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(catalog))
    sent = []
    serving = False
    profile = smoke.profile_for("gemma27b", smoke.MODAL_GPU)

    def request(port, endpoint, payload=None, timeout=180):
        if endpoint == "/v1/models":
            if not serving:
                raise URLError("no server")
            return {"data": [{"id": profile["model_id"]}]}
        assert endpoint == "/tokenize"
        sent.append(("tokenize", payload["messages"]))
        return {"count": 10}

    def start(*args, **kwargs):
        nonlocal serving
        serving = True
        return SimpleNamespace(pid=123, poll=lambda: None, wait=lambda timeout: None)

    def probe(send, fields, messages, strict):
        sent.append(("completion", messages))
        return {"status": "pass", "wall_seconds": 1}

    monkeypatch.setattr(smoke, "registered_request_plan", lambda *args: {
        "arm_requests": {}, "shared_bfcl_initial_requests": 0,
    })
    monkeypatch.setattr(smoke, "request", request)
    monkeypatch.setattr(smoke, "check_runtime", lambda *args: [("A100", "81920", "driver")])
    monkeypatch.setattr(smoke, "runtime_versions", lambda: {})
    monkeypatch.setattr(smoke.subprocess, "Popen", start)
    monkeypatch.setattr(smoke.os, "killpg", lambda *args: None)
    monkeypatch.setattr(smoke, "probe", probe)
    args = Namespace(model="gemma27b", gpu=smoke.MODAL_GPU, port=8792,
                     output=tmp_path / "report.json", registered_requests=None,
                     remaining_quota_seconds=None, development_prompts=path, runtime_id="test")
    report = smoke.run(args, catalog, verify_checkpoint=lambda _: None)
    expected = merge_consecutive_roles(MESSAGES)
    assert sent == [
        ("tokenize", smoke.SYNTHETIC), ("completion", smoke.SYNTHETIC),
        ("tokenize", expected), ("completion", expected),
    ]
    assert report["status"] == "pass"
    assert report["probes"]["bfcl"]["prompt_sha256"] == smoke.digest(smoke.canonical(MESSAGES).encode())
    assert report["probes"]["bfcl"]["merged_prompt_sha256"] == smoke.digest(smoke.canonical(expected).encode())


def test_amendment4_template_failure_cannot_select_backup(tmp_path):
    profile = smoke.profile_for("gemma27b", smoke.MODAL_GPU)
    del profile["merge_consecutive_roles"]
    report = tmp_path / "gemma27b-smoke.attempt1.json"
    report.write_text(json.dumps({
        "binding": {"profile": profile, "gpu": smoke.MODAL_GPU},
        "status": "fail", "failure_stage": "bfcl_tokenization", "error_type": "HTTPError",
    }))
    with pytest.raises(ValueError, match="Unregistered smoke profile"):
        manifest.load_reports([report])


def test_modal_rerun_archives_fail_then_preserves_pass(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setattr(runner, "OUTPUTS", tmp_path)
    volume = SimpleNamespace(reload=lambda: None, commit=lambda: None)
    monkeypatch.setattr(runner, "volume", volume, raising=False)
    catalog = tmp_path / "catalog.json"
    catalog.write_text("{}")
    monkeypatch.setattr(runner, "CATALOG", catalog)
    monkeypatch.setattr(runner, "CATALOG_SHA256", smoke.digest(catalog.read_bytes()))
    monkeypatch.setattr(smoke, "validate_catalog", lambda _: None)
    monkeypatch.setattr(smoke, "gpu_report", lambda _: [("NVIDIA A100", "81920", "driver")])
    monkeypatch.setattr(smoke, "runtime_versions", lambda: {"vllm": runner.VLLM_VERSION})

    path = tmp_path / "gemma27b-smoke.json"
    path.write_text('{"status": "fail", "failure_stage": "bfcl_tokenization"}\n')
    failed = path.read_bytes()
    path.with_suffix(".log").write_text("original failure\n")
    runner.write_checksum(path)

    passed = {"status": "pass", "binding": {
        "profile": runner.model_profile("gemma27b"), "catalog_sha256": runner.CATALOG_SHA256,
    }}

    def run_new_smoke(args, catalog, *, verify_checkpoint, server_log):
        assert not args.output.exists()
        assert server_log.read_text() == ""
        args.output.write_text(json.dumps(passed))
        server_log.write_text("passing run\n")
        return passed

    monkeypatch.setattr(smoke, "run", run_new_smoke)
    runner.smoke("gemma27b")
    archived = tmp_path / "gemma27b-smoke.attempt1.json"
    assert archived.read_bytes() == failed
    assert archived.with_suffix(".json.sha256").read_text() == f"{smoke.digest(failed)}  {archived.name}\n"
    assert archived.with_suffix(".log").read_text() == "original failure\n"
    assert run.read(path) == passed

    def unexpected(*args, **kwargs):
        pytest.fail("A successful smoke report must be reused without a new run.")

    monkeypatch.setattr(smoke, "run", unexpected)
    passing_files = (path, path.with_suffix(".json.sha256"), path.with_suffix(".log"))
    before = [(file.read_bytes(), file.stat().st_mtime_ns) for file in passing_files]
    runner.smoke("gemma27b")
    assert [(file.read_bytes(), file.stat().st_mtime_ns) for file in passing_files] == before
