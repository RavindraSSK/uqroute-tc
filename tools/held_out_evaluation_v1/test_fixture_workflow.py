"""Exercise pinned preparation, write-once evidence, and CPU scoring on invented data."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.development_audits.full_development_scoring_v1 import score_full
from tools.held_out_evaluation_v1.partition import partition
from uqroute_tc.routing.recovery import RecoveryEvidence, RecoveryState, fault_context, next_step

REPO = Path(__file__).resolve().parents[2]


def fixture_row(identity, user):
    return score_full.canonical(
        {
            "id": identity,
            "benchmark": "bfcl_v3",
            "conversation": score_full.canonical([{"role": "user", "content": user}]),
            "tools": score_full.canonical(
                [
                    {
                        "name": "lookup",
                        "parameters": {"type": "object", "properties": {"x": {"type": "integer"}}},
                    }
                ]
            ),
            "golden_answers": '[{"name":"lookup","arguments":{"x":1}}]',
            "eval_config": '{"method":"exact_match"}',
        }
    ).encode()


def reply(text):
    return score_full.canonical(
        {
            "choices": [
                {
                    "message": {"content": text},
                    "finish_reason": "stop",
                    "logprobs": {
                        "content": [
                            {
                                "token": text,
                                "bytes": list(text.encode()),
                                "logprob": -0.5,
                            }
                        ]
                    },
                }
            ],
        }
    ).encode()


class TestFixtureWorkflow(unittest.TestCase):
    def test_reference_free_dispatch_scoring_and_unknown_resume(self):
        primary = {"benchmark": "bfcl_v3", "population": "primary"}
        split = {
            "assignments": {
                "dev": primary | {"split": "development"},
                "test": primary | {"split": "test"},
            },
            "group_counts": {"primary": {"test": 1}},
            "row_counts": {"primary": {"test": 2}},
        }
        prompts, refs = partition(
            [
                (
                    "clean.jsonl",
                    [fixture_row("dev", "Excluded"), fixture_row("test", "Clean fixture")],
                ),
                ("CD.jsonl", [fixture_row("test", "Perturbed fixture")]),
            ],
            split,
        )
        workflow, frozen, parse, score = score_full.load_dependencies(REPO, score_full.policy())
        with patch.object(
            sys, "path", [str(REPO / "tools/development_audits/full_development_v1"), *sys.path]
        ):
            import audit_development as audit

            build_messages = audit.load_builder()
            candidates = [
                {
                    "case_key": row["case_key"],
                    "canonical_base_id": row["canonical_base_id"],
                    "benchmark": row["benchmark"],
                    **audit.build(
                        row["benchmark"], build_messages(row["sample"]), row["sample"]["tools"]
                    ),
                }
                for row in prompts
            ]
        task = score_full.loads(
            workflow.source_bytes(REPO)["docs/config/task1_single_sample_v1.json"]
        )
        requests = workflow.make_requests(
            candidates, score_full.unique_index(prompts), task["models"][0], task["single_sample"]
        )
        self.assertNotIn("golden_answers", score_full.canonical(requests))
        self.assertEqual(
            {r["request"]["temperature"] for r in requests}, {task["single_sample"]["temperature"]}
        )
        self.assertEqual(
            {r["request"]["max_tokens"] for r in requests}, {task["single_sample"]["max_tokens"]}
        )
        self.assertTrue(all(r["request"]["logprobs"] for r in requests))
        seen = []
        result_text = "[lookup(x=1)]"

        def fake_transport(request):
            seen.append(request)
            if request["messages"][-1]["content"] == "Perturbed fixture":
                raise TimeoutError
            return 200, reply(result_text)

        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            binding = {
                "scope": "synthetic_primary_test",
                "requests_sha256": workflow.digest(requests),
            }
            workflow.dispatch(requests, None, work, binding, frozen, fake_transport)
            clean = next(r for r in requests if r["source_file"] == "clean.jsonl")
            perturbed = next(r for r in requests if r["source_file"] == "CD.jsonl")
            clean_slot = workflow.slot(work, clean)
            unknown_slot = workflow.slot(work, perturbed)
            evidence = (clean_slot / "http_response.bin").read_bytes()
            self.assertFalse((unknown_slot / "http_response.bin").exists())
            self.assertEqual(
                workflow.loads((unknown_slot / "transport_error.json").read_bytes())["outcome"],
                "unknown; no automatic retry",
            )
            resumed = workflow.dispatch(requests, None, work, binding, frozen, fake_transport)
            self.assertEqual(resumed["resumed_without_request"], 2)
            self.assertEqual(len(seen), 2)
            self.assertEqual((clean_slot / "http_response.bin").read_bytes(), evidence)
            result = workflow.evaluate(workflow.loads(evidence), clean["benchmark"], frozen)
            self.assertEqual(
                workflow.canonical(result),
                workflow.canonical(workflow.loads((clean_slot / "validation.json").read_bytes())),
            )
            self.assertEqual(result["whole_output_scores"]["mean_token_nll"], 0.5)
            calls = parse(result_text, clean["benchmark"])
            reference = score_full.unique_index(refs)[clean["case_key"]]
            self.assertTrue(
                score(
                    reference
                    | {"benchmark": clean["benchmark"], "prediction": {"tool_calls": calls}}
                )["correct"]
            )
            context = fault_context(
                clean["request"]["messages"],
                result_text,
                calls,
                "timeout",
                {"timeout": "Synthetic timeout"},
            )
            fingerprint = context["messages_sha256"]
            self.assertEqual(
                next_step(RecoveryState(fingerprint, None, small_intent=True), 0.4),
                "stop_unknown_injection_no_resubmit",
            )
            small = RecoveryEvidence(fingerprint, result["status"], bool(calls), 0.5)
            state = RecoveryState(fingerprint, True, small_intent=True, small_response=small)
            self.assertEqual(next_step(state, 0.4), "plan_fault_conditioned_fallback")
            self.assertEqual(next_step(state, 0.5), "accept_fault_conditioned_small")
