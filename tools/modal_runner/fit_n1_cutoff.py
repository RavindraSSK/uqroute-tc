"""Fit the registered 25% cutoff for N1 `stripped` from its verified development run (CPU)."""

import argparse
from pathlib import Path

from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.experiment import fit_cutoff

from .dev_plan import verified_digest
from .n1_collection import ARM, CUTOFF, n1_plan

FRACTION = 0.25


def fit(directory, output=CUTOFF):
    summary_path, manifest_path, arm_path = (directory / name for name in (
        "run-summary.json", "manifest.json", "arms/stripped.json"))
    verified_digest(summary_path)
    binding_sha = verified_digest(manifest_path)
    arm_sha = verified_digest(arm_path)
    summary, binding, record = run.read(summary_path), run.read(manifest_path), run.read(arm_path)
    if (summary["status"] != "complete" or summary["run_manifest_sha256"] != binding_sha
            or binding["split"] != "development" or binding["arm"] != ARM or binding["plan"] != n1_plan()):
        raise ValueError("Cutoff fitting requires the completed registered N1 development run.")
    if record["arm"] != ARM or record["decision"] != "development_complete":
        raise ValueError(f"N1 development did not authorize a cutoff ({record['decision']}).")
    for name, expected in record["request_sha256s"].items():
        if verified_digest(directory / name) != expected:
            raise ValueError(f"N1 development request evidence differs: {name}")
    cutoffs = {gate: fit_cutoff(values, FRACTION) for gate, values in record["cutoff_inputs"].items()}
    if cutoffs["gate"]["cutoff"] is None:
        raise ValueError("Insufficient scored stripped development retries for a cutoff.")
    value = {"arm": ARM, "split": "development", "fault_setting": record["fault_setting"],
             "optional_referral_fraction": FRACTION, "cutoffs": cutoffs, "source_arm_sha256": arm_sha,
             "run_manifest_sha256": binding_sha, "project_revision": binding["project_revision"]}
    if output.exists():
        verified_digest(output)
        if run.read(output) != value:
            raise ValueError("An existing frozen N1 cutoff differs.")
        return value
    run.write_evidence(output, value)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Downloaded outputs/n1/dev")
    args = parser.parse_args()
    print(fit(args.input)["cutoffs"])


if __name__ == "__main__":
    main()
