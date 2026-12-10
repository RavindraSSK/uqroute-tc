import pytest

from tools.bfcl_recovery_v1 import amendment2_smoke as smoke


def test_registered_hardware_and_precision():
    assert smoke.profile_for("qwen32b", "T4")["dtype"] == "float16"
    assert smoke.profile_for("qwen32b", "A100")["dtype"] == "float16"
    assert smoke.profile_for("gemma27b", "A100")["dtype"] == "bfloat16"
    assert smoke.profile_for("gemma12b", "T4")["dtype"] == "float16"
    with pytest.raises(ValueError, match="not registered"):
        smoke.profile_for("gemma27b", "T4")


def test_catalog_rejects_non_development_case():
    ids = smoke.development_ids()
    assert {name: len(cases) for name, cases in ids.items()} == {"bfcl": 20, "toolmisusebench": 60}
    catalog = {
        name: [{"case_id": key, "prompt_id": "initial", "messages": smoke.SYNTHETIC} for key in cases]
        for name, cases in ids.items()
    }
    smoke.validate_catalog(catalog)
    catalog["bfcl"][0]["case_id"] = "unknown"
    with pytest.raises(ValueError, match="exactly the frozen development IDs"):
        smoke.validate_catalog(catalog)


def test_longest_uses_rendered_length_and_deterministic_ties():
    rows = [
        {"case_id": "b", "prompt_id": "retry", "messages": "xxxx"},
        {"case_id": "a", "prompt_id": "retry", "messages": "yyyy"},
        {"case_id": "0", "prompt_id": "initial", "messages": "z"},
    ]
    count, row = smoke.longest(rows, len)
    assert count == 4
    assert row["case_id"] == "a"


@pytest.mark.parametrize(("message", "alternative", "expected"), [
    ('{"name":"ping","parameters":{}}', -1.0, "pass"),
    ("plain text", -1.0, "fail"),
    ('{"name":"ping","parameters":{}}', float("nan"), "fail"),
])
def test_strict_probe_checks_object_and_logprobs(monkeypatch, message, alternative, expected):
    monkeypatch.setattr(smoke, "gpu_report", lambda fields: [("1234",)])
    choice = {
        "finish_reason": "stop", "message": {"content": message},
        "logprobs": {"content": [{
            "bytes": list(message.encode()), "logprob": -0.1,
            "top_logprobs": [{"logprob": alternative}],
        }]},
    }

    def send(endpoint, payload):
        assert endpoint == "/v1/chat/completions"
        assert payload["max_tokens"] == 256
        return {"choices": [choice], "usage": {"completion_tokens": 1}}

    report = smoke.probe(send, {"max_tokens": 256}, smoke.SYNTHETIC, strict=True)
    assert report["status"] == expected
    assert report["peak_sampled_gpu_memory_mib"] == [1234]


@pytest.mark.parametrize("valid", [True, False])
def test_probe_reports_preview_and_last_tokens_on_alignment_failure(monkeypatch, valid):
    monkeypatch.setattr(smoke, "gpu_report", lambda fields: [("1234",)])
    tokens = ["é" * 300, "a", "b", "<end_of_turn>" if valid else "extra"]
    content = "".join(tokens[:-1])
    choice = {
        "finish_reason": "stop", "message": {"content": content},
        "logprobs": {"content": [
            {"token": token, "bytes": list(token.encode()), "logprob": -0.1}
            for token in tokens
        ]},
    }

    def send(endpoint, payload):
        return {"choices": [choice], "usage": {"completion_tokens": len(tokens)}}

    report = smoke.probe(send, {}, smoke.SYNTHETIC, strict=False)
    assert report["alignment_valid"] is valid
    assert report["content_preview"] == content[:300]
    assert not report["parsed"]
    if valid:
        assert "last_tokens" not in report
    else:
        assert report["last_tokens"] == tokens[-3:]


def test_resume_skips_probes_and_uses_new_quota(tmp_path, monkeypatch):
    from argparse import Namespace
    from types import SimpleNamespace
    from urllib.error import URLError

    calls = []
    serving = False
    interrupted = False
    messages = '{"name":"ping","parameters":{}}'
    model = smoke.MODELS["qwen8b"][0]
    choice = {"message": {"content": messages}, "finish_reason": "stop",
              "logprobs": {"content": [{"bytes": list(messages.encode()), "logprob": -1.0}]}}

    def request(port, endpoint, payload=None, timeout=180):
        nonlocal interrupted
        if endpoint == "/v1/models":
            if not serving:
                raise URLError("no server")
            return {"data": [{"id": model}]}
        if endpoint == "/tokenize":
            return {"count": 10}
        prompt = payload["messages"][-1]["content"]
        calls.append(prompt)
        if prompt == "BFCL" and not interrupted:
            interrupted = True
            raise KeyboardInterrupt
        return {"choices": [choice], "usage": {"completion_tokens": 1}}

    def start(*args, **kwargs):
        nonlocal serving
        serving = True
        return SimpleNamespace(pid=123, poll=lambda: None, wait=lambda timeout: None)

    def stop(*args):
        nonlocal serving
        serving = False

    def gpu_report(fields):
        return [("T4", "15000", "driver")] * 2 if fields.startswith("name,") else [("100",)] * 2

    monkeypatch.setattr(smoke, "request", request)
    monkeypatch.setattr(smoke, "gpu_report", gpu_report)
    monkeypatch.setattr(smoke, "version", lambda package: smoke.ENGINE)
    monkeypatch.setattr(smoke, "check_access", lambda model: None)
    monkeypatch.setattr(smoke, "runtime_versions", lambda: {"torch": "fake", "cuda": "fake"})
    monkeypatch.setattr(smoke.subprocess, "Popen", start)
    monkeypatch.setattr(smoke.os, "killpg", stop)
    catalog = {key: [{"case_id": key, "prompt_id": "initial",
                      "messages": [{"role": "user", "content": prompt}]}]
               for key, prompt in (("bfcl", "BFCL"), ("toolmisusebench", "ToolMisuseBench"))}
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text("{}")
    args = Namespace(model="qwen8b", gpu="T4", port=8792, output=tmp_path / "out.json",
                     registered_requests=None, remaining_quota_seconds=1,
                     development_prompts=catalog_path, runtime_id="fake")
    with pytest.raises(KeyboardInterrupt):
        smoke.run(args, catalog)
    args.remaining_quota_seconds = 100000
    report = smoke.run(args, catalog)
    assert report["status"] == "pass"
    assert calls == [smoke.SYNTHETIC[-1]["content"], "BFCL", "BFCL", "ToolMisuseBench"]
    assert [a["remaining_quota_seconds"] for a in report["attempts"]] == [1, 100000]
    assert report["attempts"][1]["unfinished_probes"] == ["bfcl", "toolmisusebench"]
    args.remaining_quota_seconds = 0
    report = smoke.run(args, catalog)
    assert (report["status"], report["failure_stage"]) == ("fail", "quota")
    assert len(calls) == 4
    args.runtime_id = "different"
    with pytest.raises(ValueError, match="different smoke configuration"):
        smoke.run(args, catalog)


def test_quota_includes_kaggle_restarts():
    assert smoke.project_seconds(20, 86401, "T4") == 86461
    assert smoke.project_seconds(20, 86401, "A100") == 86421


def test_catalog_export_is_deterministic_and_rejects_eval(tmp_path, monkeypatch):
    import json
    from zipfile import ZipFile

    from tools.bfcl_recovery_v1 import amendment2_catalog as catalog

    bfcl, toolmisuse = tmp_path / "b.zip", tmp_path / "t.zip"
    approved = {"bfcl": {"dev-b"}, "toolmisusebench": {"dev-t"}}
    monkeypatch.setattr(catalog, "development_ids", lambda: approved)
    data = json.dumps({"messages": smoke.SYNTHETIC})
    with ZipFile(bfcl, "w") as out:
        out.writestr("calls/initial/dev-b.json", data)
        out.writestr("calls/transient/small/dev-b/schema_drift/original/standard.json", data)
    with ZipFile(toolmisuse, "w") as out:
        out.writestr("development_initial/dev-t.json", data)
        out.writestr("evaluation_initial/eval-t.json", "unreadable evaluation record")

    def evidence(path):
        if path.name.startswith("bfcl"):
            return {"archive_sha256": catalog.digest(bfcl.read_bytes())}
        return {"archive": {"sha256": catalog.digest(toolmisuse.read_bytes())}}

    monkeypatch.setattr(catalog, "read", evidence)
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    assert catalog.export_catalog(bfcl, toolmisuse, a) == catalog.export_catalog(bfcl, toolmisuse, b)
    assert a.read_bytes() == b.read_bytes()
    assert len(json.loads(a.read_bytes())["bfcl"]) == 2
    with ZipFile(bfcl, "a") as out:
        out.writestr("calls/initial/eval-b.json", "must reject the case ID before reading")
    with pytest.raises(ValueError, match="non-development case ID"):
        catalog.export_catalog(bfcl, toolmisuse, a)


@pytest.mark.parametrize(
    ("a100", "large", "fallback_a", "fallback_b"),
    [(True, False, "qwen32b", "gemma12b"), (False, False, "qwen14b", "gemma12b"),
     (True, True, "qwen32b", "gemma27b")],
)
def test_manifest_follows_fallback_order(a100, large, fallback_a, fallback_b):
    from tools.bfcl_recovery_v1.amendment2_manifest import build_manifest

    reports = {}
    for key in (("qwen8b", "T4"), ("llama8b", "T4"), ("qwen32b", "T4"),
                ("qwen32b", "A100"), ("qwen14b", "T4"), ("gemma12b", "T4"), ("gemma27b", "A100")):
        fail = key == ("qwen32b", "T4")
        pair = "B" if key[0].startswith(("llama", "gemma")) else "A"
        counts = {arm: 0 for arm in smoke.REGISTERED_ARMS if arm.startswith(pair + ".")}
        reports[key] = {"status": "fail" if fail else "pass", "projected_seconds": 15,
                        "failure_stage": "quota" if fail else None, "sha256": "-".join(key),
                        "startup_seconds": 15,
                        "probes": {name: {"status": "pass", "wall_seconds": 1}
                                   for name in ("synthetic", "bfcl", "toolmisusebench")},
                        "binding": {"catalog_sha256": "catalog", "request_plan": {
                            "arm_requests": counts, "shared_bfcl_initial_requests": 0,
                        }}}
    manifest = build_manifest(reports, {"nrp_a100": a100, "nrp_a100_80gb": large,
                                        "kaggle_remaining_quota_seconds": 90,
                                        "availability_evidence": "mock allocations"})
    arms = manifest["arms"]
    assert arms["A.BFCL.original"]["fallback_attempts"][0]["failure_stage"] == "quota"
    for arm, model in (("A.BFCL.original", fallback_a), ("B.BFCL.original", fallback_b)):
        assert arms[arm]["chosen_profile"]["fallback"]["profile"] == smoke.profile_for(
            model, "A100" if model in {"qwen32b", "gemma27b"} else "T4")
    assert manifest["ready_for_collection"]
    assert manifest["kaggle_budget"]["projected_seconds"] == (
        30 + (15 if fallback_a == "qwen14b" else 0) + (15 if fallback_b == "gemma12b" else 0))


@pytest.mark.parametrize(("quota", "expected_drops", "ready"), [
    (40, [], True),
    (35, ["A.BFCL.structured"], True),
    (25, ["A.BFCL.structured", "A.ToolMisuseBench.original"], True),
    (15, ["A.BFCL.structured", "A.ToolMisuseBench.original", "B.BFCL.original"], True),
    (9, ["A.BFCL.structured", "A.ToolMisuseBench.original", "B.BFCL.original"], False),
])
def test_manifest_drops_arms_only_to_fit_aggregate_quota(quota, expected_drops, ready):
    from tools.bfcl_recovery_v1.amendment2_manifest import build_manifest

    reports = {}
    for model, gpu in (("qwen8b", "T4"), ("qwen32b", "T4"),
                       ("llama8b", "T4"), ("gemma12b", "T4")):
        pair = "B" if model.startswith(("llama", "gemma")) else "A"
        counts = {arm: 4 for arm in smoke.REGISTERED_ARMS if arm.startswith(pair + ".")}
        reports[model, gpu] = {
            "status": "pass", "startup_seconds": 2, "sha256": model,
            "probes": {name: {"status": "pass", "wall_seconds": 1}
                       for name in ("synthetic", "bfcl", "toolmisusebench")},
            "binding": {"catalog_sha256": "catalog", "request_plan": {
                "arm_requests": counts, "shared_bfcl_initial_requests": 0,
            }},
        }
    manifest = build_manifest(reports, {"nrp_a100": False, "nrp_a100_80gb": False,
                                        "kaggle_remaining_quota_seconds": quota,
                                        "availability_evidence": "mock allocations"})
    assert manifest["kaggle_budget"]["projected_before_drops_seconds"] == 40
    assert [drop["arm"] for drop in manifest["dropped_arms"]] == expected_drops
    assert all(drop["reason"] == "aggregate_kaggle_quota" for drop in manifest["dropped_arms"])
    assert manifest["arms"]["A.BFCL.original"]["status"] == "pass"
    assert manifest["ready_for_collection"] is ready


@pytest.mark.parametrize("model", ["qwen8b", "llama8b"])
def test_amendment3_requires_an_exact_a10(monkeypatch, model):
    assert smoke.profile_for(model, "A10")["dtype"] == "float16"
    monkeypatch.setattr(smoke, "version", lambda package: smoke.ENGINE)
    monkeypatch.setattr(smoke, "gpu_report", lambda fields: [("NVIDIA A10", "23028", "driver")])
    assert smoke.check_runtime(model, "A10")[0][0] == "NVIDIA A10"
    monkeypatch.setattr(smoke, "gpu_report", lambda fields: [("NVIDIA A10G", "23028", "driver")])
    with pytest.raises(ValueError, match="requires one NVIDIA A10"):
        smoke.check_runtime(model, "A10")
    monkeypatch.setattr(smoke, "gpu_report", lambda fields: [("NVIDIA A100 80GB", "81920", "driver")])
    with pytest.raises(ValueError, match="requires one NVIDIA A10"):
        smoke.check_runtime(model, "A10")
    with pytest.raises(ValueError, match="not registered"):
        smoke.profile_for("qwen32b", "A10")


def test_amendment3_small_backups_follow_a10_failure():
    from tools.bfcl_recovery_v1.amendment2_manifest import build_manifest

    quota = {"nrp_a100": False, "nrp_a100_80gb": False, "nrp_a100_quota": 0,
             "kaggle_remaining_quota_seconds": 1000, "availability_evidence": "quota fixture"}

    def report(status="pass"):
        return {"status": status, "failure_stage": "runtime" if status == "fail" else None,
                "startup_seconds": 2, "sha256": "fixture",
                "probes": {name: {"status": "pass", "wall_seconds": 1}
                           for name in ("synthetic", "bfcl", "toolmisusebench")},
                "binding": {"catalog_sha256": "fixture", "request_plan": {
                    "arm_requests": dict.fromkeys(smoke.REGISTERED_ARMS, 4),
                    "shared_bfcl_initial_requests": 0,
                }}}

    reports = {
        ("qwen8b", "T4"): report(),
        ("llama8b", "A10"): report("fail"),
        ("llama8b", "T4"): report(),
        ("qwen32b", "T4"): report("fail"),
        ("qwen14b", "T4"): report(),
        ("gemma12b", "T4"): report(),
    }
    pending = build_manifest(reports, quota, amendment3=True)
    assert pending["arms"]["A.BFCL.original"]["status"] == "pending"
    assert not pending["ready_for_collection"]

    reports["qwen8b", "A10"] = report()
    manifest = build_manifest(reports, quota, amendment3=True)
    assert manifest["ready_for_collection"]
    a = manifest["arms"]["A.BFCL.original"]
    b = manifest["arms"]["B.BFCL.original"]
    assert a["chosen_profile"]["small"]["gpu"] == "A10"
    assert [r["gpu"] for r in a["fallback_attempts"]] == ["T4", "T4"]
    assert [r["gpu"] for r in b["small_attempts"]] == ["A10", "T4"]
    assert b["chosen_profile"]["fallback"]["profile"]["model_id"] == "google/gemma-3-12b-it"
    assert "qwen8b/T4" not in manifest["kaggle_budget"]["profiles"]
    with pytest.raises(ValueError, match="zero NRP A100 quota"):
        build_manifest(reports, quota | {"nrp_a100_quota": 1}, amendment3=True)


@pytest.mark.parametrize(("filename", "model", "optional_secret"), [
    ("amendment3-small-smoke-job.yaml", "qwen8b", True),
    ("amendment3-llama8b-smoke-job.yaml", "llama8b", False),
])
def test_amendment3_job_requests_only_one_a10(filename, model, optional_secret):
    import yaml

    job = yaml.safe_load((smoke.ROOT / "infra/nrp" / filename).read_text())
    spec = job["spec"]["template"]["spec"]
    container, = spec["containers"]
    assert job["metadata"]["namespace"] == "trace-ai"
    assert spec["nodeSelector"] == {"nvidia.com/gpu.product": "NVIDIA-A10"}
    assert "priorityClassName" not in spec
    for bucket in ("requests", "limits"):
        assert container["resources"][bucket]["nvidia.com/gpu"] == 1
        assert container["resources"][bucket]["memory"] == "32Gi"
    assert container["image"].startswith("vllm/vllm-openai@sha256:")
    script = container["command"][-1]
    assert "72737945324ba36a79f905a59aae9ddbf706f2ca2317e9d4a170fbe882e30ca4" in script
    preflight = script.index("sha256sum --check --strict")
    import_check = script.index('python3 -c "import tools.bfcl_recovery_v1.amendment2_smoke"')
    freeze = script.index("python3 -m pip freeze --all")
    smoke_start = script.index("exec python3 -m tools.bfcl_recovery_v1.amendment2_smoke")
    assert preflight < import_check < freeze < smoke_start
    env = {entry["name"]: entry for entry in container["env"]}
    assert env["SMOKE_MODEL"]["value"] == model
    assert env["HF_TOKEN"]["valueFrom"]["secretKeyRef"]["key"] == "HF_TOKEN"
    assert env["HF_TOKEN"]["valueFrom"]["secretKeyRef"]["optional"] is optional_secret
    assert spec["volumes"][0]["persistentVolumeClaim"]["claimName"] == "uqroute-amendment3"



def test_amendment3_staging_uses_the_shared_rwo_pvc():
    import yaml

    folder = smoke.ROOT / "infra/nrp"
    pvc = yaml.safe_load((folder / "amendment3-pvc.yaml").read_text())
    pod = yaml.safe_load((folder / "amendment3-stage-pod.yaml").read_text())
    assert pod["metadata"]["namespace"] == pvc["metadata"]["namespace"] == "trace-ai"
    assert pvc["metadata"]["name"] == "uqroute-amendment3"
    assert pvc["spec"] == {
        "storageClassName": "rook-ceph-block", "accessModes": ["ReadWriteOnce"],
        "resources": {"requests": {"storage": "60Gi"}},
    }
    assert pod["spec"]["volumes"][0]["persistentVolumeClaim"]["claimName"] == pvc["metadata"]["name"]
    assert pod["spec"]["containers"][0]["volumeMounts"][0]["mountPath"] == "/workspace"
