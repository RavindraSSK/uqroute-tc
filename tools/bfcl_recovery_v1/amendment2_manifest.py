"""Resolve Amendment 2 serving contingencies from completed smoke reports."""

import argparse
import json
from math import isfinite
from pathlib import Path

from uqroute_tc.inference.pilot import _atomic_json

from .amendment2_smoke import MODELS, REGISTERED_ARMS, count_requests, profile_for, project_seconds
from .run import read
from .simulator import digest


PRIMARY_ARM = "A.BFCL.original"
QUOTA_DROP_ORDER = ("A.BFCL.structured", "A.ToolMisuseBench.original", "B.BFCL.original")
REQUIRED_PROBES = {"synthetic", "bfcl", "toolmisusebench"}


def passed_probes(report):
    probes = report.get("probes", {})
    return set(probes) == REQUIRED_PROBES and all(p["status"] == "pass" for p in probes.values())


def kaggle_projection(arms, profiles, reports):
    active = {}
    for arm in arms:
        for key in profiles[arm]:
            if key[1] == "T4":
                active.setdefault(key, set()).add(arm)
    seconds = 0
    for key, retained in sorted(active.items()):
        report = reports[key]
        remaining_requests = count_requests(report["binding"]["request_plan"], retained)
        runtime = max(probe["wall_seconds"] for probe in report["probes"].values()) * remaining_requests
        seconds += project_seconds(report["startup_seconds"], runtime, "T4")
    return seconds, active


def load_reports(paths):
    reports = {}
    for path in paths:
        data = path.read_bytes()
        report = json.loads(data)
        binding = report["binding"]
        model = next((key for key, values in MODELS.items()
                      if values[0] == binding["profile"]["model_id"]), None)
        gpu = binding["gpu"]
        if model is None or binding["profile"] != profile_for(model, gpu):
            raise ValueError(f"Unregistered smoke profile in {path.name}.")
        key = model, gpu
        if key in reports:
            raise ValueError(f"Duplicate smoke report for {key}.")
        if report["status"] not in {"pass", "fail"}:
            raise ValueError(f"Smoke report {path.name} is incomplete.")
        if report["status"] == "fail" and not report.get("failure_stage"):
            raise ValueError(f"Smoke report {path.name} is missing its failure stage.")
        if report["status"] == "pass" and (
                not report["quota_pass"] or not isfinite(report["projected_seconds"])
                or report["projected_seconds"] < 0
                or not passed_probes(report)):
            raise ValueError(f"Smoke report {path.name} has inconsistent pass status.")
        reports[key] = report | {"sha256": digest(data)}
    return reports


def build_manifest(reports, allocation):
    a100, a100_80gb = allocation["nrp_a100"], allocation["nrp_a100_80gb"]
    quota = allocation["kaggle_remaining_quota_seconds"]
    if type(a100) is not bool or type(a100_80gb) is not bool or (a100_80gb and not a100):
        raise ValueError("Report consistent boolean A100 and 80 GB A100 availability.")
    if type(quota) is not int or quota < 0:
        raise ValueError("Report nonnegative remaining Kaggle quota in seconds.")
    if not isinstance(allocation.get("availability_evidence"), str) or not allocation["availability_evidence"].strip():
        raise ValueError("Provide evidence of the reported allocation availability.")
    catalogs = {report["binding"]["catalog_sha256"] for report in reports.values()}
    if len(catalogs) != 1:
        raise ValueError("The available smoke reports must bind to one development catalog.")

    def attempt(key):
        model, gpu = key
        report = reports.get(key)
        row = {"profile": profile_for(model, gpu), "gpu": gpu}
        if report is None:
            return row | {"status": "pending"}
        quota_only = report.get("failure_stage") == "quota" and passed_probes(report)
        eligible = quota_only and key != ("qwen32b", "T4")
        return row | {
            "status": "pass" if eligible else report["status"],
            "smoke_status": report["status"], "failure_stage": report.get("failure_stage"),
            "report_sha256": report["sha256"],
        }

    def fallback_a():
        first = ("qwen32b", "T4")
        tries = [first]
        if attempt(first)["status"] == "fail":
            tries.append(("qwen32b", "A100") if a100 else ("qwen14b", "T4"))
        return tries

    selections = {}
    profiles = {}
    for arm, (pair, _, _) in REGISTERED_ARMS.items():
        small_key = ("qwen8b" if pair == "A" else "llama8b", "T4")
        small = attempt(small_key)
        if small["status"] != "pass":
            selections[arm] = {
                "status": small["status"], "small": small, "fallback_attempts": [], "chosen_profile": None,
            }
            continue
        keys = fallback_a() if pair == "A" else [("gemma27b", "A100") if a100_80gb else ("gemma12b", "T4")]
        fallback = attempt(keys[-1])
        passed = fallback["status"] == "pass"
        selections[arm] = {
            "status": fallback["status"], "small": small, "fallback_attempts": [attempt(key) for key in keys],
            "chosen_profile": {"small": small, "fallback": fallback} if passed else None,
        }
        if passed:
            profiles[arm] = (small_key, keys[-1])
    retained = set(profiles)
    projection, active_kaggle = kaggle_projection(retained, profiles, reports)
    before_drops = projection
    dropped = []
    for arm in QUOTA_DROP_ORDER:
        if projection <= quota:
            break
        if arm not in retained:
            continue
        previous = projection
        retained.remove(arm)
        projection, active_kaggle = kaggle_projection(retained, profiles, reports)
        record = {"arm": arm, "reason": "aggregate_kaggle_quota",
                  "projected_before_seconds": previous, "projected_after_seconds": projection,
                  "remaining_quota_seconds": quota}
        dropped.append(record)
        selections[arm].update(status="dropped", chosen_profile=None, drop_reason=record["reason"])
    return {
        "catalog_sha256": next(iter(catalogs)),
        "allocation": allocation, "arms": selections, "dropped_arms": dropped,
        "report_sha256s": {"/".join(key): report["sha256"] for key, report in sorted(reports.items())},
        "kaggle_budget": {"projected_before_drops_seconds": before_drops,
                          "projected_seconds": projection, "remaining_seconds": quota,
                          "within_quota": projection <= quota,
                          "profiles": ["/".join(key) for key in sorted(active_kaggle)]},
        "ready_for_collection": (
            projection <= quota and selections[PRIMARY_ARM]["status"] == "pass"
            and all(arm["status"] != "pending" for arm in selections.values())),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allocation", type=Path, required=True)
    parser.add_argument("--report", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path,
                        default=Path("docs/evidence/amendment2_preflight_manifest.json"))
    args = parser.parse_args()
    manifest = build_manifest(load_reports(args.report), read(args.allocation))
    _atomic_json(args.output, manifest)
    checksum = digest(args.output.read_bytes())
    args.output.with_suffix(args.output.suffix + ".sha256").write_text(
        f"{checksum}  {args.output.name}\n", encoding="utf-8",
    )
    print(f"{checksum}  {args.output}")


if __name__ == "__main__":
    main()
