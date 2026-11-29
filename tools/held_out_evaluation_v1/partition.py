"""Partition primary test inputs before decoding prompts or references.

This in-memory step is exercised with fixtures. Real dataset access requires
an approved protocol and a runner that verifies the benchmark and split bytes.
"""

from __future__ import annotations

from tools.development_audits.full_development_v1.common import (
    BENCHMARKS,
    SAMPLE_FIELDS,
    SOURCE_FILES,
    loads,
    sha,
)
from uqroute_tc.data.identity import canonical_base_id, is_multi_turn


def partition(sources, split):
    """Return selected prompt rows and reference rows as separate payloads."""
    assignments = split["assignments"]
    for label in assignments.values():
        if (
            set(label) != {"benchmark", "population", "split"}
            or label["benchmark"] not in BENCHMARKS
            or label["population"] not in {"primary", "sensitivity_only"}
            or label["split"] not in {"development", "test"}
        ):
            raise ValueError("Invalid split assignment")
    primary = {group for group, label in assignments.items() if label["population"] == "primary"}
    allowed = {group for group in primary if assignments[group]["split"] == "test"}
    if not allowed or len(allowed) != split["group_counts"]["primary"]["test"]:
        raise ValueError("Primary test group count differs")
    prompts = {}
    references = {}
    clean = set()
    seen = set()
    seen_files = set()
    for source_file, lines in sources:
        if source_file not in SOURCE_FILES or source_file in seen_files:
            raise ValueError("Unexpected source file")
        seen_files.add(source_file)
        for line in lines:
            if not line.strip():
                continue
            try:
                row = loads(line)
                if not isinstance(row, dict):
                    raise ValueError("Source row must be an object")
                if is_multi_turn(row):
                    continue
                row_id = row["id"]
                benchmark = row["benchmark"]
                group = canonical_base_id(row_id, primary)
                key = f"{source_file}:{row_id}"
                if assignments[group]["benchmark"] != benchmark or key in seen:
                    raise ValueError("Duplicate or inconsistent identity")
                seen.add(key)
                if group not in allowed:
                    continue
                sample = {field: row[field] for field in SAMPLE_FIELDS if field in row}
                for field in ("perturbation", "conversation", "tools"):
                    if field in sample:
                        sample[field] = loads(sample[field])
                answers = loads(row["golden_answers"])
                scoring = loads(row["eval_config"])
                if (
                    not isinstance(sample["conversation"], list)
                    or not isinstance(sample["tools"], list)
                    or not isinstance(answers, list)
                    or not isinstance(scoring, dict)
                ):
                    raise ValueError("Invalid selected nested fields")
                if source_file == "clean.jsonl":
                    if group in clean:
                        raise ValueError("Duplicate clean anchor")
                    clean.add(group)
                prompts[key] = {
                    "case_key": key,
                    "source_file": source_file,
                    "row_id": row_id,
                    "canonical_base_id": group,
                    "benchmark": benchmark,
                    "split": "test",
                    "population": "primary",
                    "source_line_sha256": sha(line.rstrip(b"\r\n")),
                    "sample": sample,
                }
                references[key] = {
                    "case_key": key,
                    "golden_answers": answers,
                    "eval_config": scoring,
                }
            except (ValueError, TypeError, KeyError):
                raise ValueError("Source identity or selected payload failed validation") from None
    if clean != allowed or len(prompts) != split["row_counts"]["primary"]["test"]:
        raise ValueError("Primary test row or clean-anchor count differs")
    keys = sorted(prompts)
    return [prompts[key] for key in keys], [references[key] for key in keys]
