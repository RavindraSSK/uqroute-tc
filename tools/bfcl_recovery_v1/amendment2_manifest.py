"""Resolve registered serving contingencies from completed smoke reports."""

import argparse
import json
from math import isfinite
from pathlib import Path

from uqroute_tc.inference.pilot import _atomic_json

from .amendment2_smoke import (
    DEVELOPMENT_CATALOG_SHA256,
    MODAL_GPU,
    MODELS,
    REGISTERED_ARMS,
    count_requests,
    profile_for,
    projected_seconds_for,
)
from .run import read
from .simulator import digest


PRIMARY_ARM = "A.BFCL.original"
QUOTA_DROP_ORDER = ("A.BFCL.structured", "A.ToolMisuseBench.original", "B.BFCL.original")
REQUIRED_PROBES = {"synthetic", "bfcl", "toolmisusebench"}


def passed_probes(report):
    probes = report.get("probes", {})
    return set(probes) == REQUIRED_PROBES and all(p["status"] == "pass" for p in probes.values())


def budget_projection(arms, profiles, reports, gpu, *, rule="registered_v4"):
    active = {}
    for arm in arms:
        for key in profiles[arm]:
            if key[1] == gpu:
                active.setdefault(key, set()).add(arm)
    seconds = 0
    for key, retained in sorted(active.items()):
        report = reports[key]
        remaining_requests = count_requests(report["binding"]["request_plan"], retained)
        seconds += projected_seconds_for(
            report["probes"], remaining_requests, report["startup_seconds"], gpu, rule=rule,
        )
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


def report_projections(reports):
    result = {}
    for (model, gpu), report in sorted(reports.items()):
        row = {"projected_seconds_registered_v4": None, "projected_seconds_v6": None}
        if report["status"] == "pass":
            if not passed_probes(report):
                raise ValueError(f"All smoke probes must pass for {model}/{gpu}.")
            count = report["binding"]["registered_requests"]
            for rule in ("registered_v4", "v6"):
                row[f"projected_seconds_{rule}"] = projected_seconds_for(
                    report["probes"], count, report["startup_seconds"], gpu, rule=rule,
                )
        result[f"{model}/{gpu}"] = row
    return result


def build_manifest(reports, allocation, *, amendment3=False, amendment4=False, amendment6=False):
    if sum((amendment3, amendment4, amendment6)) > 1:
        raise ValueError("Choose only one amendment.")
    modal = amendment4 or amendment6
    rule = "v6" if amendment6 else "registered_v4"
    budget_gpu, budget_provider = (MODAL_GPU, "modal") if modal else ("T4", "kaggle")
    quota = allocation[f"{budget_provider}_remaining_quota_seconds"]
    if type(quota) is not int or quota < 0:
        raise ValueError(f"Report nonnegative remaining {budget_provider} quota in seconds.")
    if not isinstance(allocation.get("availability_evidence"), str) or not allocation["availability_evidence"].strip():
        raise ValueError("Provide evidence of the reported allocation availability.")
    catalogs = {report["binding"]["catalog_sha256"] for report in reports.values()}
    if len(catalogs) != 1:
        raise ValueError("The available smoke reports must bind to one development catalog.")
    if modal:
        number = 6 if amendment6 else 4
        if any(gpu != MODAL_GPU for _, gpu in reports):
            raise ValueError(f"Amendment {number} accepts only Modal A100-80GB smoke reports.")
        if catalogs != {DEVELOPMENT_CATALOG_SHA256} or any(
            report.get("failure_stage") == "catalog_check" for report in reports.values()
        ):
            raise ValueError(f"Amendment {number} requires the registered development catalog.")
        if any(report.get("failure_stage") == "quota" for report in reports.values()):
            raise ValueError(f"Amendment {number} applies quota to the aggregate projection only.")
    else:
        number = 3 if amendment3 else 2
        a100, a100_80gb = allocation["nrp_a100"], allocation["nrp_a100_80gb"]
        if type(a100) is not bool or type(a100_80gb) is not bool or (a100_80gb and not a100):
            raise ValueError("Report consistent boolean A100 and 80 GB A100 availability.")
        if any(gpu == MODAL_GPU for _, gpu in reports):
            raise ValueError("Use --amendment-4 for Modal A100-80GB reports.")
        if amendment3:
            if a100 or a100_80gb or type(allocation.get("nrp_a100_quota")) is not int or allocation["nrp_a100_quota"] != 0:
                raise ValueError("Amendment 3 requires the recorded zero NRP A100 quota.")
        elif any(gpu == "A10" for _, gpu in reports):
            raise ValueError("Use --amendment-3 for NVIDIA A10 reports.")

    comparison = report_projections(reports) if amendment6 else None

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

    def modal_fallback(pair):
        primary, backup = ("qwen32b", "qwen14b") if pair == "A" else ("gemma27b", "gemma12b")
        first = (primary, MODAL_GPU)
        return [first, (backup, MODAL_GPU)] if attempt(first)["status"] == "fail" else [first]

    def choose_small(model):
        gpu = MODAL_GPU if modal else "A10" if amendment3 else "T4"
        keys = [(model, gpu)]
        if amendment3 and attempt(keys[0])["status"] == "fail":
            keys.append((model, "T4"))
        return keys[-1], [attempt(key) for key in keys]

    selections = {}
    profiles = {}
    for arm, (pair, _, _) in REGISTERED_ARMS.items():
        small_key, small_attempts = choose_small("qwen8b" if pair == "A" else "llama8b")
        small = small_attempts[-1]
        small_evidence = {"small": small}
        if amendment3:
            small_evidence["small_attempts"] = small_attempts
        if small["status"] != "pass":
            selections[arm] = {
                "status": small["status"], **small_evidence, "fallback_attempts": [], "chosen_profile": None,
            }
            continue
        if modal:
            keys = modal_fallback(pair)
        elif pair == "A":
            keys = fallback_a()
        else:
            keys = [("gemma27b", "A100") if a100_80gb else ("gemma12b", "T4")]
        fallback = attempt(keys[-1])
        passed = fallback["status"] == "pass"
        selections[arm] = {
            "status": fallback["status"], **small_evidence, "fallback_attempts": [attempt(key) for key in keys],
            "chosen_profile": {"small": small, "fallback": fallback} if passed else None,
        }
        if passed:
            profiles[arm] = (small_key, keys[-1])
    retained = set(profiles)
    projection, active_profiles = budget_projection(retained, profiles, reports, budget_gpu, rule=rule)
    before_drops = projection
    dropped = []
    for arm in QUOTA_DROP_ORDER:
        if projection <= quota:
            break
        if arm not in retained:
            continue
        previous = projection
        retained.remove(arm)
        projection, active_profiles = budget_projection(retained, profiles, reports, budget_gpu, rule=rule)
        record = {"arm": arm, "reason": f"aggregate_{budget_provider}_quota",
                  "projected_before_seconds": previous, "projected_after_seconds": projection,
                  "remaining_quota_seconds": quota}
        dropped.append(record)
        selections[arm].update(status="dropped", chosen_profile=None, drop_reason=record["reason"])
    return {
        "catalog_sha256": next(iter(catalogs)),
        **({"amendment": number} if number != 2 else {}),
        **({"report_projections": comparison} if amendment6 else {}),
        "allocation": allocation, "arms": selections, "dropped_arms": dropped,
        "report_sha256s": {"/".join(key): report["sha256"] for key, report in sorted(reports.items())},
        f"{budget_provider}_budget": {"projected_before_drops_seconds": before_drops,
                          "projected_seconds": projection, "remaining_seconds": quota,
                          "within_quota": projection <= quota,
                          "profiles": ["/".join(key) for key in sorted(active_profiles)]},
        "ready_for_collection": (
            projection <= quota and selections[PRIMARY_ARM]["status"] == "pass"
            and all(arm["status"] != "pending" for arm in selections.values())),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allocation", type=Path, required=True)
    parser.add_argument("--report", type=Path, action="append", required=True)
    amendment = parser.add_mutually_exclusive_group()
    amendment.add_argument("--amendment-3", action="store_true")
    amendment.add_argument("--amendment-4", action="store_true")
    amendment.add_argument("--amendment-6", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    number = 6 if args.amendment_6 else 4 if args.amendment_4 else 3 if args.amendment_3 else 2
    output = args.output or Path(f"docs/evidence/amendment{number}_preflight_manifest.json")
    manifest = build_manifest(
        load_reports(args.report), read(args.allocation),
        amendment3=args.amendment_3, amendment4=args.amendment_4, amendment6=args.amendment_6,
    )
    newline = "\n" if args.amendment_6 else None
    _atomic_json(output, manifest, newline=newline)
    checksum = digest(output.read_bytes())
    output.with_suffix(output.suffix + ".sha256").write_text(
        f"{checksum}  {output.name}\n", encoding="utf-8", newline=newline,
    )
    print(f"{checksum}  {output}")


if __name__ == "__main__":
    main()
