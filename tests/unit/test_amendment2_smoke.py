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
