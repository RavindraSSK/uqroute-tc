import json
import pathlib
import re
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from tools.bfcl_recovery_v1 import amendment2_manifest as manifest
from tools.bfcl_recovery_v1 import amendment2_smoke as registered
from tools.modal_runner import app as runner


def test_modal_image_registration_from_windows(monkeypatch):
    sdk = Mock()
    image = sdk.Image.from_registry.return_value
    for method in (
        image.entrypoint, image.run_commands, image.apt_install, image.env,
        image.add_local_dir, image.add_local_file,
    ):
        method.return_value = image

    windows_repo = pathlib.PureWindowsPath("C:/src/uqroute-tc")
    with monkeypatch.context() as windows:
        windows.setitem(sys.modules, "modal", sdk)
        windows.setattr(pathlib, "Path", pathlib.PureWindowsPath)
        windows.setattr(registered, "ROOT", windows_repo)
        runpy.run_path(runner.__file__)

    sdk.Image.from_registry.assert_called_once_with(runner.IMAGE)
    commands = image.run_commands.call_args_list[0].args
    assert image.method_calls[:4] == [
        call.entrypoint([]), call.run_commands(*commands), call.apt_install("git"),
        call.run_commands("git --version"),
    ]
    assert any('exec python3 "$@"' in command for command in commands)
    assert any('exec python3 -m pip "$@"' in command for command in commands)
    assert any(f"assert version('vllm') == '{runner.VLLM_VERSION}'" in command for command in commands)

    env, = image.env.call_args.args
    assert env["HF_HOME"] == "/vol/hf"
    assert env["PYTHONPATH"].split(":") == ["/root/uqroute-tc", "/root/uqroute-tc/src", "/root"]
    mounts = sdk.App.return_value.function.call_args_list
    assert len(mounts) == 9  # download_weights, smoke, dev, eval, n1_run, a9_run, a10_run, a11_run,
    # c_eval
    for mount in mounts:
        assert list(mount.kwargs["volumes"]) == ["/vol"]
    for mount in [*image.add_local_dir.call_args_list, *image.add_local_file.call_args_list]:
        local, remote = mount.args
        assert local.is_relative_to(windows_repo)
        assert remote.startswith("/root/uqroute-tc/") and "\\" not in remote


def test_modal_model_profiles_preserve_revision_and_precision():
    prior_gpu = {
        "qwen8b": "A10", "qwen32b": "A100", "llama8b": "A10",
        "gemma27b": "A100", "qwen14b": "T4", "gemma12b": "T4", "qwen72b": "A100",
    }
    assert set(runner.MODELS) == set(prior_gpu)
    for model, gpu in prior_gpu.items():
        assert runner.model_profile(model) == registered.profile_for(model, gpu)
    with pytest.raises(ValueError, match="Unknown model"):
        runner.model_profile("unknown")


def test_modal_settings_match_registration():
    assert runner.GPU == "A100-80GB"
    assert runner.VLLM_VERSION == "0.30.0"
    server = registered.read(
        registered.ROOT / "docs/config/task1_single_sample_v1.json"
    )["single_sample"]["server"]
    assert runner.MAX_MODEL_LEN == server["max_model_len"] == 8192
    assert runner.SAMPLING == {
        "temperature": 0.01, "top_p": 0.8, "top_k": 20, "repetition_penalty": 1.05,
        "seed": 42, "max_tokens": 256, "logprobs": True, "top_logprobs": 5,
    }
    assert runner.CATALOG_SHA256 == (
        "72737945324ba36a79f905a59aae9ddbf706f2ca2317e9d4a170fbe882e30ca4"
    )
    for job in (registered.ROOT / "infra/nrp").glob("amendment3-*job.yaml"):
        assert f"image: {runner.IMAGE}" in job.read_text()


def test_amendment4_files_have_no_hub_credentials():
    files = (
        "docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_4_MODAL_A100.md",
        "tools/bfcl_recovery_v1/amendment2_manifest.py",
        "tools/bfcl_recovery_v1/amendment2_smoke.py",
        "tools/modal_runner/README.md",
        "tools/modal_runner/app.py",
        "tests/unit/test_amendment2_smoke.py",
        "tests/unit/test_amendment4_modal.py",
    )
    token_pattern = re.compile(r"\b" + "hf" + r"_[a-zA-Z0-9]{16,}\b")
    for file in files:
        assert token_pattern.search((registered.ROOT / file).read_text()) is None, file


@pytest.mark.parametrize(
    ("hardware", "stage"),
    [
        ([("NVIDIA A100-SXM4-40GB", "40960", "driver")], "gpu_check"),
        ([("NVIDIA H100 80GB", "81920", "driver")], "gpu_check"),
        ([("NVIDIA A100-SXM4-80GB", "81920", "driver")], "catalog_check"),
    ],
)
def test_modal_preflight_fails_before_inference(tmp_path, monkeypatch, hardware, stage):
    events = []
    catalog = tmp_path / "development-prompts.json"
    catalog.write_text("{}")
    monkeypatch.setattr(runner, "CATALOG", catalog)
    monkeypatch.setattr(runner, "OUTPUTS", tmp_path)
    monkeypatch.setattr(runner, "volume", SimpleNamespace(
        reload=lambda: events.append("reload"), commit=lambda: events.append("commit"),
    ), raising=False)
    monkeypatch.setattr(registered, "gpu_report", lambda fields: hardware)
    monkeypatch.setattr(registered, "runtime_versions", lambda: {"vllm": "0.30.0"})
    monkeypatch.setattr(registered, "run", lambda *a, **kw: pytest.fail("Inference was reached"))
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")

    with pytest.raises(RuntimeError, match=stage):
        runner.smoke("qwen8b")
    output = tmp_path / "qwen8b-smoke.json"
    report = json.loads(output.read_bytes())
    assert report["failure_stage"] == stage
    assert report["hardware"] == [list(device) for device in hardware]
    assert (tmp_path / "qwen8b-smoke.log").is_file()
    assert (tmp_path / "qwen8b-smoke.json.sha256").read_text().split()[0] == registered.digest(
        output.read_bytes()
    )
    assert events == ["reload", "commit"]


def test_modal_smoke_reuses_registered_runner(tmp_path, monkeypatch):
    events = []
    catalog = tmp_path / "development-prompts.json"
    catalog.write_text("{}")
    monkeypatch.setattr(runner, "CATALOG", catalog)
    monkeypatch.setattr(runner, "CATALOG_SHA256", registered.digest(catalog.read_bytes()))
    monkeypatch.setattr(runner, "OUTPUTS", tmp_path)
    monkeypatch.setattr(runner, "volume", SimpleNamespace(
        reload=lambda: events.append("reload"), commit=lambda: events.append("commit"),
    ), raising=False)
    monkeypatch.setattr(registered, "gpu_report", lambda fields: [
        ("NVIDIA A100-SXM4-80GB", "81920", "driver"),
    ])
    monkeypatch.setattr(registered, "runtime_versions", lambda: {"vllm": "0.30.0"})
    monkeypatch.setattr(registered, "validate_catalog", lambda data: events.append("validate"))
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")

    def run(args, data, *, verify_checkpoint, server_log):
        assert args.model == "gemma27b"
        assert args.gpu == runner.GPU
        assert args.runtime_id == runner.IMAGE
        assert data == {}
        assert verify_checkpoint is runner.verify_cached_weights
        assert server_log == tmp_path / "gemma27b-smoke.log"
        events.append("smoke")
        report = {"status": "pass"}
        args.output.write_text(json.dumps(report))
        return report

    monkeypatch.setattr(registered, "run", run)
    runner.smoke("gemma27b")
    assert events == ["reload", "validate", "smoke", "commit"]
    assert (tmp_path / "gemma27b-smoke.json.sha256").is_file()


def test_modal_entrypoint_downloads_first(monkeypatch):
    calls = []
    monkeypatch.setattr(runner, "download_weights", SimpleNamespace(
        remote=lambda model: calls.append(("download", model)),
    ))
    monkeypatch.setattr(runner, "smoke", SimpleNamespace(
        remote=lambda model: calls.append(("smoke", model)),
    ))
    runner.main("qwen8b")
    assert calls == [("download", "qwen8b"), ("smoke", "qwen8b")]
    with pytest.raises(ValueError, match="Use --pair"):
        runner.main("qwen8b", step="eval")
    with pytest.raises(ValueError, match="Use --pair"):
        runner.main("qwen8b", step="dev")
    assert len(calls) == 2


def test_amendment4_manifest_cli_uses_backups_and_registered_drop_order(tmp_path, monkeypatch):
    def write(name, data):
        path = tmp_path / name
        path.write_text(json.dumps(data))
        return path

    allocation = write("allocation.json", {
        "modal_remaining_quota_seconds": 13,
        "availability_evidence": "Mocked Modal budget",
    })
    cmd = ["manifest", "--amendment-4", "--allocation", str(allocation)]
    for model in runner.MODELS:
        failed = model in {"qwen32b", "gemma27b"}
        arms = [arm for arm in registered.REGISTERED_ARMS if arm.startswith(
            "A." if model.startswith("qwen") else "B."
        )]
        report = {
            "binding": {
                "profile": runner.model_profile(model), "gpu": runner.GPU,
                "catalog_sha256": runner.CATALOG_SHA256,
                "request_plan": {
                    "arm_requests": dict.fromkeys(arms, 2),
                    "shared_bfcl_initial_requests": 0,
                },
            },
            "status": "fail" if failed else "pass",
            "failure_stage": "model_load" if failed else None,
            "probes": {} if failed else {
                p: {"status": "pass", "wall_seconds": 1} for p in manifest.REQUIRED_PROBES
            },
            "quota_pass": not failed, "projected_seconds": 10, "startup_seconds": 1,
        }
        cmd.extend(["--report", str(write(f"{model}.json", report))])

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", cmd)
    manifest.main()
    output = tmp_path / "docs/evidence/amendment4_preflight_manifest.json"
    result = json.loads(output.read_bytes())
    assert result["amendment"] == 4
    for arm, backup in (("A.BFCL.original", "qwen14b"), ("B.BFCL.original", "gemma12b")):
        first, second = result["arms"][arm]["fallback_attempts"]
        assert first["failure_stage"] == "model_load"
        assert second["profile"] == runner.model_profile(backup)
    assert [row["arm"] for row in result["dropped_arms"]] == [
        "A.BFCL.structured", "A.ToolMisuseBench.original",
    ]
    assert all(row["reason"] == "aggregate_modal_quota" for row in result["dropped_arms"])
    assert result["ready_for_collection"]
    assert result["modal_budget"]["projected_seconds"] == 12
    assert output.with_suffix(".json.sha256").read_text().split()[0] == registered.digest(
        output.read_bytes()
    )
