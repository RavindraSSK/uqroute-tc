"""Regressions for the production ledger, context limits and recovery staging."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from tools.held_out_evaluation_v1.execution import digest, dispatch, replay
from tools.held_out_evaluation_v1.recovery import make_recovery_rows
from tools.held_out_evaluation_v1.serve import local_tokens


def anchor(key):
    messages = [{"role": "system", "content": "Tools"}, {"role": "user", "content": key}]
    body = {"model": "small", "messages": messages, "max_tokens": 1024}
    return {
        "case_key": key,
        "canonical_base_id": key,
        "benchmark": "bfcl_v3",
        "source_file": "clean.jsonl",
        "messages_sha256": digest(messages),
        "request": body,
        "request_sha256": digest(body),
    }


class TestExecution(unittest.TestCase):
    def test_confirmed_unknown_is_never_sent_again(self):
        rows = [anchor("one"), anchor("two")]
        calls = []

        def caller(body, mark):
            key = body["messages"][-1]["content"]
            calls.append(key)
            mark()
            if key == "one":
                raise TimeoutError
            return 200, b'{"usage":{"prompt_tokens":15}}'

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "run"
            args = {
                "limit": 2,
                "budget_seconds": 30,
                "prompt_tokens": {"one": 15, "two": 15},
                "session_id": "fixture",
            }
            dispatch(root, rows, "a" * 64, caller, **args)
            states = replay(root, rows, "a" * 64)
            self.assertEqual(
                [status for status, _, _ in states.values()], ["response_unknown", "unattempted"]
            )
            dispatch(root, rows, "a" * 64, caller, **args)
            self.assertEqual(calls, ["one", "two"])
            self.assertEqual(replay(root, rows, "a" * 64)["two"][0], "returned")
            with self.assertRaisesRegex(ValueError, "different approved plan"):
                dispatch(root, rows, "b" * 64, caller, **args)

    def test_context_checks_preserve_completion_allowance(self):
        row = anchor("one")
        tokenizer = SimpleNamespace(apply_chat_template=MagicMock(return_value=[1] * 2))
        self.assertEqual(local_tokens([row], tokenizer, 1026), {"one": [1, 1]})
        with self.assertRaisesRegex(ValueError, "overflow"):
            local_tokens([row], tokenizer, 1025)

    def test_recovery_candidates_require_known_parsed_initial_and_share_history(self):
        rows = [anchor("ready"), anchor("missing"), anchor("no_call")]
        states = {
            "ready": ("returned", b'{"choices":[{"message":{"content":"lookup()"}}]}', None),
            "missing": ("submission_unknown", None, None),
            "no_call": ("returned", b'{"choices":[{"message":{"content":"prose"}}]}', None),
        }

        def parser(raw, _):
            return [{"name": "lookup"}] if raw == "lookup()" else []

        episodes, small, fallback = make_recovery_rows(
            "qwen15b", rows, states, {"timeout": "Timed out"}, parser, "fallback"
        )
        self.assertEqual(
            [r["injection_status"] for r in episodes],
            ["eligible_pending", "initial_unknown", "no_fault_injected"],
        )
        self.assertEqual(len(small), 1)
        self.assertEqual(len(fallback), 1)
        self.assertEqual(small[0]["request"]["messages"], fallback[0]["request"]["messages"])
        self.assertNotEqual(small[0]["request_sha256"], fallback[0]["request_sha256"])
