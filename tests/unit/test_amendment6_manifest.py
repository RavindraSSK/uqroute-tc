import sys
from pathlib import Path

import pytest

from tools.bfcl_recovery_v1 import amendment2_manifest as manifest
from tools.bfcl_recovery_v1 import amendment2_smoke as smoke
from tools.bfcl_recovery_v1.run import ROOT

EVIDENCE = ROOT / "docs/evidence"
ALLOCATION = EVIDENCE / "amendment4/allocation.json"
REPORT_PATHS = sorted((EVIDENCE / "amendment4/smoke").glob("*-smoke.json"))


def test_legacy_projection_reproduces_amendment4_manifest():
    reports = manifest.load_reports(REPORT_PATHS)
    for (_, gpu), report in reports.items():
        assert smoke.projected_seconds_for(
            report["probes"], report["binding"]["registered_requests"], report["startup_seconds"], gpu,
        ) == report["projected_seconds"]
    original = manifest.build_manifest(reports, manifest.read(ALLOCATION), amendment4=True)
    assert original == manifest.read(EVIDENCE / "amendment4_preflight_manifest.json")
    assert original["modal_budget"]["projected_before_drops_seconds"] == pytest.approx(69911, abs=1)


def test_amendment6_cli_keeps_all_registered_arms(tmp_path, monkeypatch):
    reports = manifest.load_reports(REPORT_PATHS)
    monkeypatch.chdir(tmp_path)
    args = ["manifest", "--amendment-6", "--allocation", str(ALLOCATION)]
    for report in REPORT_PATHS:
        args.extend(("--report", str(report)))
    monkeypatch.setattr(sys, "argv", args)
    manifest.main()

    filename = "amendment6_preflight_manifest.json"
    path = Path("docs/evidence") / filename
    data = manifest.read(path)
    assert data["amendment"] == 6
    assert data["ready_for_collection"] is True
    assert data["dropped_arms"] == []
    assert set(data["arms"]) == set(smoke.REGISTERED_ARMS)
    assert all(arm["status"] == "pass" for arm in data["arms"].values())
    budget = data["modal_budget"]
    assert budget["projected_before_drops_seconds"] == budget["projected_seconds"]
    assert budget["projected_seconds"] == pytest.approx(22520.78, abs=0.01)
    assert budget["projected_seconds"] < budget["remaining_seconds"] == 29000

    for (model, gpu), report in reports.items():
        row = data["report_projections"][f"{model}/{gpu}"]
        assert row["projected_seconds_registered_v4"] == report["projected_seconds"]
        benchmark_wall_seconds = max(report["probes"][key]["wall_seconds"] for key in (
            "bfcl", "toolmisusebench",
        ))
        assert row["projected_seconds_v6"] == (
            report["startup_seconds"] + benchmark_wall_seconds * report["binding"]["registered_requests"]
        )

    sidecar = path.with_suffix(".json.sha256")
    assert sidecar.read_text() == f"{manifest.digest(path.read_bytes())}  {filename}\n"
    assert path.read_bytes() == (EVIDENCE / filename).read_bytes()
    assert sidecar.read_bytes() == (EVIDENCE / sidecar.name).read_bytes()


def test_amendment6_still_requires_synthetic_pass():
    reports = manifest.load_reports(REPORT_PATHS)
    report = reports["qwen8b", smoke.MODAL_GPU]
    report["probes"]["synthetic"]["status"] = "fail"
    with pytest.raises(ValueError, match="All smoke probes must pass"):
        manifest.build_manifest(reports, manifest.read(ALLOCATION), amendment6=True)


def test_amendment6_uses_the_slower_of_both_benchmarks():
    probes = {
        "synthetic": {"wall_seconds": 9},
        "bfcl": {"wall_seconds": 1},
        "toolmisusebench": {"wall_seconds": 2},
    }
    assert smoke.projected_seconds_for(probes, 5, 10, smoke.MODAL_GPU, rule="v6") == 20
