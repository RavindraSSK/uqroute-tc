import io
import json
import tarfile
import zipfile

import pytest

from tools.release import build, calls


def test_parse_key_shapes():
    assert calls.parse_key("initial/multi_turn_base_1")["role"] == "initial"
    k = calls.parse_key("transient/small/multi_turn_base_1/timeout/original/standard")
    assert (k["setting"], k["role"], k["fault"], k["arm"]) == (
        "transient",
        "small",
        "timeout",
        "original",
    )
    c = calls.parse_key("persistent/continuation/multi_turn_base_1/abc/2-0")
    assert (c["role"], c["state"], c["step"]) == ("continuation", "abc", "2-0")
    t = calls.parse_key("toolmisusebench/task_1/retry")
    assert (t["source"], t["role"]) == ("toolmisusebench", "retry")
    with pytest.raises(ValueError):
        calls.parse_key("transient/small/x")


def saved(key):
    return {
        "binding": {"key": key, "model": "m", "messages_sha256": "h"},
        "messages": [{"role": "user", "content": "hi"}],
        "response": {
            "choice": {"message": {"content": "{}"}, "logprobs": {"content": []}},
            "action": None,
            "nll": 0.5,
            "seconds": 1.0,
            "usage": {},
        },
        "token_evidence": {"valid": True},
    }


def test_records_verify_each_sidecar(tmp_path):
    path = tmp_path / "x.zip"
    data = json.dumps(saved("initial/case_1")).encode()
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("calls/initial/case_1.json", data)
        z.writestr("calls/initial/case_1.json.sha256", f"{calls.sha256(data)}  case_1.json\n")
    (record,) = calls.records(path, "x")
    assert record["response_text"] == "{}" and "logprobs" not in record
    assert "logprobs" in next(calls.records(path, "x", keep_logprobs=True))
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("calls/initial/case_1.json", data)
        z.writestr("calls/initial/case_1.json.sha256", "0" * 64 + "  case_1.json\n")
    with pytest.raises(ValueError):
        list(calls.records(bad, "bad"))


def test_committed_manifest_is_current():
    value = build.manifest()
    assert build.MANIFEST.read_text(encoding="utf-8") == build.render(value)
    assert value["total_calls"] == 10096 and value["unique_calls"]["total"] == 7764


def test_bundle_is_deterministic(tmp_path, monkeypatch):
    value = build.manifest()
    monkeypatch.setattr(build, "export", lambda out: None)  # JSONL export covered elsewhere
    first, n = build.bundle(tmp_path / "a", value)
    second, _ = build.bundle(tmp_path / "b", value)
    assert first.read_bytes() == second.read_bytes()
    with tarfile.open(fileobj=io.BytesIO(first.read_bytes())) as tar:
        names = tar.getnames()
    assert len(names) == n and "uqroute-tc-calls-v1/DATASHEET.md" in names
