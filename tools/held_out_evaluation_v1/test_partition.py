"""Check isolation of a synthetic held-out partition."""

import json
import unittest

from tools.held_out_evaluation_v1.partition import partition

DEV = "synthetic_dev"
TEST = "synthetic_test"
SENSITIVITY = "bfcl_v3__BFCL_v3_multiple__multiple_99"
SENSITIVITY_VARIANT = "bfcl_v3__BFCL_v3_multiple_type_A__same_name_multiple_type_A_99"


def raw_line(identifier, *, held_out=False):
    encoded = "[]" if held_out else "unselected-payload-must-not-decode"
    return json.dumps(
        {
            "id": identifier,
            "benchmark": "bfcl_v3",
            "conversation": encoded,
            "tools": encoded,
            "golden_answers": '["test-reference-sentinel"]' if held_out else encoded,
            "eval_config": "{}" if held_out else encoded,
        }
    ).encode()


class TestPartition(unittest.TestCase):
    def setUp(self):
        self.split = {
            "assignments": {
                DEV: {"benchmark": "bfcl_v3", "population": "primary", "split": "development"},
                TEST: {"benchmark": "bfcl_v3", "population": "primary", "split": "test"},
                SENSITIVITY: {
                    "benchmark": "bfcl_v3",
                    "population": "sensitivity_only",
                    "split": "test",
                },
            },
            "group_counts": {"primary": {"test": 1}},
            "row_counts": {"primary": {"test": 2}},
        }
        self.sources = {
            "clean.jsonl": [raw_line(DEV), raw_line(TEST, held_out=True)],
            "CD.jsonl": [raw_line(TEST, held_out=True)],
            "same_name_A.jsonl": [raw_line(SENSITIVITY_VARIANT)],
        }

    def test_skips_nested_payloads_outside_primary_test_and_separates_references(self):
        prompts, refs = partition(self.sources.items(), self.split)
        self.assertEqual({row["canonical_base_id"] for row in prompts}, {TEST})
        self.assertEqual(
            {(row["split"], row["population"]) for row in prompts}, {("test", "primary")}
        )
        self.assertEqual([row["case_key"] for row in prompts], [row["case_key"] for row in refs])
        self.assertNotIn("test-reference-sentinel", json.dumps(prompts))
        self.assertIn("test-reference-sentinel", json.dumps(refs))

    def test_rejects_selected_malformed_nested_payload(self):
        self.sources["CD.jsonl"] = [raw_line(TEST)]
        with self.assertRaisesRegex(ValueError, "selected payload failed"):
            partition(self.sources.items(), self.split)

    def test_rejects_duplicate_case_and_missing_anchor(self):
        perturbed = self.sources["CD.jsonl"]
        self.sources["CD.jsonl"] = perturbed * 2
        with self.assertRaisesRegex(ValueError, "identity"):
            partition(self.sources.items(), self.split)
        self.sources["CD.jsonl"] = perturbed
        self.sources["clean.jsonl"] = [raw_line(DEV)]
        self.split["row_counts"]["primary"]["test"] = 1
        with self.assertRaisesRegex(ValueError, "clean-anchor"):
            partition(self.sources.items(), self.split)

    def test_rejects_count_mismatch(self):
        self.split["row_counts"]["primary"]["test"] = 3
        with self.assertRaisesRegex(ValueError, "row or clean-anchor"):
            partition(self.sources.items(), self.split)
