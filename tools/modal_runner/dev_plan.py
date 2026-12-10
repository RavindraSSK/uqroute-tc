"""Validate the frozen Modal plan before allocating a GPU."""

from tools.bfcl_recovery_v1 import amendment2_manifest as manifest
from tools.bfcl_recovery_v1 import amendment2_smoke as smoke
from tools.bfcl_recovery_v1.run import ROOT, read
from tools.bfcl_recovery_v1.simulator import digest

EVIDENCE = ROOT / "docs/evidence"
PREFLIGHT = EVIDENCE / "amendment6_preflight_manifest.json"
SMOKE_REPORTS = EVIDENCE / "amendment4/smoke"


def verified_digest(path):
    checksum = digest(path.read_bytes())
    if path.with_suffix(path.suffix + ".sha256").read_bytes() != (
        f"{checksum}  {path.name}\n".encode()
    ):
        raise ValueError(f"Checksum mismatch: {path.name}")
    return checksum


def load_pair(pair, preflight=PREFLIGHT, reports_dir=SMOKE_REPORTS):
    if pair not in {"A", "B"}:
        raise ValueError("The development step requires --pair A or --pair B.")
    preflight_sha = verified_digest(preflight)
    plan = read(preflight)
    if plan.get("amendment") != 6 or plan.get("ready_for_collection") is not True:
        raise ValueError("The Amendment 6 manifest is not ready for collection.")
    if plan.get("catalog_sha256") != smoke.DEVELOPMENT_CATALOG_SHA256:
        raise ValueError("The development catalog differs from the registration.")
    selected = {
        arm: row["chosen_profile"] for arm, row in plan["arms"].items()
        if manifest.REGISTERED_ARMS[arm][0] == pair and row["status"] == "pass"
    }
    if not selected:
        raise ValueError(f"Pair {pair} has no retained arms.")
    profiles = next(iter(selected.values()))
    selected_models = (
        {"small": {"qwen8b"}, "fallback": {"qwen32b", "qwen14b"}} if pair == "A"
        else {"small": {"llama8b"}, "fallback": {"gemma27b", "gemma12b"}}
    )
    if any(profile != profiles for profile in selected.values()):
        raise ValueError("Retained arms for a pair disagree on serving profiles.")
    models, counts, seconds = {}, {}, {}
    for role in ("small", "fallback"):
        entry = profiles[role]
        model = next((name for name, expected in smoke.MODELS.items()
                      if entry["profile"]["model_id"] == expected[0]), None)
        if model not in selected_models[role] or entry["gpu"] != smoke.MODAL_GPU or entry["profile"] != smoke.profile_for(
            model, smoke.MODAL_GPU
        ):
            raise ValueError(f"The chosen {role} profile differs from what the runtime serves.")
        path = reports_dir / f"{model}-smoke.json"
        if entry["status"] != "pass" or verified_digest(path) != entry["report_sha256"]:
            raise ValueError(f"The chosen {role} smoke evidence differs from the manifest.")
        report = manifest.load_reports([path])[model, smoke.MODAL_GPU]
        if report["status"] != "pass" or report["binding"]["catalog_sha256"] != plan["catalog_sha256"]:
            raise ValueError(f"The chosen {role} did not pass on the registered catalog.")
        count = smoke.count_requests(report["binding"]["request_plan"], selected)
        models[role] = model
        counts[role] = count
        seconds[role] = smoke.projected_seconds_for(
            report["probes"], count, report["startup_seconds"], smoke.MODAL_GPU, rule="v6",
        )
    return {"pair": pair, "arms": list(selected), "preflight_sha256": preflight_sha,
            "models": models, "profiles": {role: row["profile"] for role, row in profiles.items()},
            "registered_requests": counts, "projected_seconds": seconds}
