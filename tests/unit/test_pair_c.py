import json

import pytest

from tools.bfcl_recovery_v1 import amendment2_smoke as smoke
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import canonical, digest
from tools.modal_runner import pair_c
from uqroute_tc.inference.pilot import token_evidence

SMALL = {
    "model_id": "Qwen/Qwen3-8B",
    "model_revision": "r",
    "tokenizer_revision": "r",
    "dtype": "float16",
}
BIG = smoke.profile_for("qwen72b", smoke.MODAL_GPU)
MESSAGES = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
KEY = "transient/small/multi_turn_base_1/timeout/original/standard"


class Budget:
    def check(self):
        pass

    def checkpoint(self, **_):
        pass


def saved_call(root, key, profile, messages, action=None):
    path = root / "calls" / (key + ".json")
    choice = {"finish_reason": "stop", "message": {"content": "not json"}, "logprobs": None}
    row = {
        "binding": pair_c.request_binding(key, profile, messages),
        "messages": messages,
        "response": {"choice": choice, "action": action, "nll": None},
        "token_evidence": token_evidence(choice),
    }
    run.write_evidence(path, row)
    return path


def ledger(tmp_path, source):
    partitions = {"bfcl": ({"multi_turn_base_1"}, {"multi_turn_base_9"})}
    return pair_c.SeededEvalLedger(tmp_path / "out", Budget(), {"binding": 1}, partitions, source)


def test_qwen72b_profile_is_registered_for_modal_a100_only():
    assert BIG == {
        "model_id": "Qwen/Qwen2.5-72B-Instruct-AWQ",
        "model_revision": "698703eae6604af048a3d2f509995dc302088217",
        "tokenizer_revision": "698703eae6604af048a3d2f509995dc302088217",
        "dtype": "float16",
    }
    with pytest.raises(ValueError):
        smoke.profile_for("qwen72b", "T4")
    config = run.read(pair_c.CONFIG)
    assert config["fallback"]["profile"] == BIG and config["small_pair"] == "A"


def test_request_binding_matches_what_the_ledger_stores(tmp_path):
    base = run.Ledger(tmp_path / "plain", lambda _: None, {"b": 1})
    calls = []
    base.request(
        KEY,
        SMALL,
        MESSAGES,
        lambda m: (
            calls.append(m)
            or {
                "choice": {"finish_reason": "stop", "message": {"content": "x"}, "logprobs": None},
                "action": None,
                "nll": None,
            }
        ),
    )
    stored = json.loads((tmp_path / "plain/calls" / (KEY + ".json")).read_text())
    assert stored["binding"] == pair_c.request_binding(KEY, SMALL, MESSAGES)


def test_matching_request_is_copied_not_sent(tmp_path):
    source = tmp_path / "source"
    saved_call(source, KEY, SMALL, MESSAGES)
    led = ledger(tmp_path, source)

    def never(_):
        raise AssertionError("a matching saved request must not be sent")

    led.request(KEY, SMALL, MESSAGES, never)
    assert led.counts["seeded"] == 1 and led.counts["reused"] == 1
    copied = tmp_path / "out/calls" / (KEY + ".json")
    assert copied.read_bytes() == (source / "calls" / (KEY + ".json")).read_bytes()


def test_different_model_or_messages_is_sent(tmp_path):
    source = tmp_path / "source"
    fallback_key = KEY.replace("/small/", "/fallback/")
    saved_call(source, fallback_key, {"model_id": "Qwen/Qwen3-32B-AWQ"}, MESSAGES)
    led = ledger(tmp_path, source)
    sent = []

    def infer(messages):
        sent.append(messages)
        return {
            "choice": {"finish_reason": "stop", "message": {"content": "x"}, "logprobs": None},
            "action": None,
            "nll": None,
        }

    led.request(fallback_key, BIG, MESSAGES, infer)
    assert sent == [MESSAGES] and led.counts["seeded"] == 0 and led.counts["new"] == 1


def test_corrupted_seed_is_refused(tmp_path):
    source = tmp_path / "source"
    path = saved_call(source, KEY, SMALL, MESSAGES)
    path.with_suffix(".json.sha256").write_text(f"{'0' * 64}  {path.name}\n")
    with pytest.raises(ValueError, match="Checksum mismatch"):
        ledger(tmp_path, source).request(KEY, SMALL, MESSAGES, None)


def test_allocation_must_cover_projection(tmp_path):
    plan = {"eval_projected_seconds": {"small": 100.0, "fallback": 900.0}}
    path = tmp_path / "allocation.json"
    with pytest.raises(ValueError, match="Record the remaining"):
        pair_c.check_allocation(plan, path)
    run.write_evidence(
        path, {"modal_remaining_quota_seconds": 999, "availability_evidence": "screenshot"}
    )
    with pytest.raises(ValueError, match="does not cover"):
        pair_c.check_allocation(plan, path)
    run.write_evidence(
        path, {"modal_remaining_quota_seconds": 1000, "availability_evidence": "screenshot"}
    )
    assert pair_c.check_allocation(plan, path)["modal_remaining_quota_seconds"] == 1000


def test_seed_source_must_be_the_committed_pair_a_run(tmp_path):
    source = tmp_path / "A"
    source.mkdir()
    (source / "manifest.json").write_bytes(pair_c.SOURCE_MANIFEST.read_bytes())
    (source / "manifest.json.sha256").write_bytes(
        pair_c.SOURCE_MANIFEST.with_suffix(".json.sha256").read_bytes()
    )
    assert pair_c.check_seed_source(source) == digest(pair_c.SOURCE_MANIFEST.read_bytes())
    (source / "manifest.json").write_text(canonical({"other": True}))
    with pytest.raises(ValueError, match="differs"):
        pair_c.check_seed_source(source)
