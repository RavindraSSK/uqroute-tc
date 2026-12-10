"""Fit the registered development-only 25% cutoffs from verified Modal outputs."""

import argparse
from pathlib import Path

from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.experiment import fit_cutoff

from .dev_plan import load_pair, verified_digest
from .dev_records import validate_case_ids, validate_request_key
from .toolmisuse_dev import toolmisuse_ids

FRACTION = 0.25


def arm_cutoffs(record):
    if record["split"] != "development" or record["decision"] != "development_complete":
        raise ValueError("Cutoff fitting requires complete registered development evidence.")
    return {gate: fit_cutoff(candidates, FRACTION) for gate, candidates in record["cutoff_inputs"].items()}


def fit_pair(pair, directory, output):
    plan = load_pair(pair)
    summary_path = directory / "run-summary.json"
    verified_digest(summary_path)
    summary = run.read(summary_path)
    binding_path = directory / "manifest.json"
    binding_sha = verified_digest(binding_path)
    binding = run.read(binding_path)
    if (summary["status"] != "complete" or binding["split"] != "development"
            or binding["plan"] != plan or summary["run_manifest_sha256"] != binding_sha):
        raise ValueError("Cutoff fitting requires the registered completed development run.")

    split = run.read(run.ROOT / "config/bfcl_multiturn_panel_v1.json")["split"]
    bfcl = (set(split["frozen_development_case_ids"]), set(split["frozen_evaluation_case_ids"]))
    validate_case_ids(binding["case_ids"], *bfcl)
    if binding["case_ids"] != split["frozen_development_case_ids"]:
        raise ValueError("Cutoff inputs differ from the frozen BFCL development panel.")
    partitions = {"bfcl": bfcl}
    if "A.ToolMisuseBench.original" in plan["arms"]:
        partitions["toolmisusebench"] = toolmisuse_ids()
    publish = {}
    for arm in plan["arms"]:
        path = directory / "arms" / f"{arm}.json"
        arm_sha = verified_digest(path)
        record = run.read(path)
        if (record["arm"] != arm or summary["arm_record_sha256s"][arm] != arm_sha):
            raise ValueError(f"Development arm evidence differs from the summary: {arm}")
        for name, expected in record["request_sha256s"].items():
            evidence = (directory / name).resolve()
            if (not evidence.is_relative_to((directory / "calls").resolve())
                    or verified_digest(evidence) != expected):
                raise ValueError(f"Development request evidence differs: {name}")
            saved = run.read(evidence)
            key = saved["binding"]["key"]
            validate_request_key(key, partitions)
            if name != f"calls/{key}.json":
                raise ValueError(f"Development request key differs from its path: {name}")
        if record["decision"] != "development_complete":
            print(f"{arm}: no cutoff published ({record['decision']})")
            continue
        cutoffs = arm_cutoffs(record)
        if any(value["eligible"] and value["cutoff"] is None for value in cutoffs.values()) or cutoffs["gate"]["cutoff"] is None:
            raise ValueError(f"Insufficient usable development retries for {arm}.")
        publish[output / f"{arm}.json"] = {
            "arm": arm, "split": "development", "fault_setting": record["fault_setting"],
            "optional_referral_fraction": FRACTION, "cutoffs": cutoffs,
            "source_arm_sha256": arm_sha, "run_manifest_sha256": binding_sha,
            "project_revision": binding["project_revision"],
        }
    for path, value in publish.items():
        if path.exists():
            verified_digest(path)
            if run.read(path) != value:
                raise ValueError(f"An existing frozen cutoff differs: {path}")
    for path, value in publish.items():
        if not path.exists():
            run.write_evidence(path, value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", choices=("A", "B"), required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=run.ROOT / "docs/evidence/amendment6/cutoff")
    args = parser.parse_args()
    fit_pair(args.pair, args.input, args.output)


if __name__ == "__main__":
    main()
