"""Revalidate corrected static development archives and fit proposed operating points."""

from __future__ import annotations

import argparse
import json
import tempfile
from collections import Counter
from fractions import Fraction
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from tools.development_audits.development_completion_v1 import calibration
from tools.development_audits.full_development_scoring_v1 import score_full
from tools.development_audits.llama_full_development_scoring_v1 import score_llama_full
from tools.development_audits.qwen7b_full_development_scoring_v1 import score_qwen7b_full

REPO = Path(__file__).resolve().parents[3]
MODELS = {
    "qwen15b": (score_full, (572, 174)),
    "llama3b": (score_llama_full, (621, 181)),
    "qwen7b": (score_qwen7b_full, (790, 204)),
}
PANELS = ("official_reference_compliance", "tooleyes_relevance")
REBUILT = {
    "attestation_sha256": "288e3a13d58344dbfb3880b6eaafc30ee01d78850a3748f80b353a340a9f3bd4",
    "inventory_sha256": "f580efca236cf7b31245b87b541ef1d23cb23f3e6e71ad67459a963ad7d4a365",
}
CAP = Fraction(1, 4)
INDEX = "metadata/export_file_hashes.json"


def extract_verified(path, destination, rules):
    """Extract only members present in the independently pinned file index."""
    raw_archive = score_full.regular(path)
    if score_full.sha(raw_archive) != rules["archive_sha256"]:
        raise ValueError(f"Wrong archived bytes for {path.name}")
    with ZipFile(BytesIO(raw_archive)) as archive:
        names = archive.namelist()
        expected = rules["evidence_file_sha256"]
        if len(set(names)) != len(names) or set(names) != expected.keys():
            raise ValueError("Archive member set differs")
        exported = score_full.loads(archive.read(INDEX))
        if exported != {name: digest for name, digest in expected.items() if name != INDEX}:
            raise ValueError("Original export index differs from scoring policy")
        for name, digest in expected.items():
            member = Path(name)
            if member.is_absolute() or ".." in member.parts:
                raise ValueError("Unsafe archive member path")
            raw = archive.read(name)
            if score_full.sha(raw) != digest:
                raise ValueError(f"Archive member fingerprint differs: {name}")
            target = destination / member
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as output:
                output.write(raw)
    return len(expected)


def recover_rows(scorer, archive, bundle, inventory_path, staging, expected_matches):
    rules = scorer.policy()
    extracted = staging / "archive"
    files = extract_verified(archive, extracted, rules)
    replay_path = staging / "replay"
    workflow, frozen, parser, evaluator = scorer.load_dependencies(REPO, rules)
    manifest, requests = workflow.load_plan(
        REPO, extracted / "prepared", rules["prepared_manifest_sha256"]
    )
    if (
        manifest["model_settings"]["model_id"] != rules["model_id"]
        or manifest["selection"] != "full-development"
        or len(requests) != rules["request_count"]
        or dict(Counter(row["benchmark"] for row in requests)) != rules["by_benchmark"]
    ):
        raise ValueError("Model or prepared request population differs")
    refs, inventory = scorer.development_inputs(bundle, inventory_path, rules | REBUILT, {})
    coverage = scorer.construction_coverage(requests, inventory, rules)
    workflow.replay(
        REPO,
        extracted / "prepared",
        rules["prepared_manifest_sha256"],
        extracted / "run",
        replay_path,
    )
    for name in ("summary.json", "records.json"):
        if scorer.loads((replay_path / name).read_bytes()) != scorer.loads(
            (extracted / "replay" / name).read_bytes()
        ):
            raise ValueError(f"Fresh replay differs from archived {name}")
    replay = scorer.unique_index(scorer.loads((replay_path / "records.json").read_bytes()))
    normalized = []
    for request in requests:
        key = request["case_key"]
        folder = extracted / "run/cases" / scorer.sha(key.encode())
        raw = scorer.loads((folder / "http_response.bin").read_bytes())
        validation = scorer.loads((folder / "validation.json").read_bytes())
        record = replay[key]
        result = scorer.score_case(
            request, raw, refs[key], inventory[key], parser, evaluator, workflow, frozen, validation
        )
        probability_evidence = result["whole_output_scores"]
        normalized.append(
            {
                "case_key": key,
                "canonical_base_id": request["canonical_base_id"],
                "benchmark": request["benchmark"],
                "panel": result["panel"],
                "source_file": request["source_file"],
                "error": not result["official_score"]["correct"],
                "score": probability_evidence["mean_token_nll"]
                if probability_evidence is not None
                else None,
                "has_usable_call": record["status"] == "complete"
                and record["parser_status"] == "calls"
                and bool(record["parsed_calls_json_view"]),
            }
        )
    matches = tuple(
        sum(not row["error"] for row in normalized if row["panel"] == panel) for panel in PANELS
    )
    if matches != expected_matches:
        raise ValueError(f"Rebuilt references failed aggregate score reconciliation: {matches}")
    return normalized, {
        "archive_sha256": rules["archive_sha256"],
        "verified_members": files,
        "prepared_manifest_sha256": rules["prepared_manifest_sha256"],
        "original_sidecar_sha256": {key: rules[key] for key in REBUILT},
        "rebuilt_sidecar_sha256": REBUILT,
        "rebuilt_per_case_lineage_and_original_replay_verified": True,
        "scored_rows": len(normalized),
        "panel_counts": coverage["by_panel"],
        "matches_by_panel": dict(zip(PANELS, matches, strict=True)),
    }


def fit_cap(scores):
    """Select an inclusive acceptance threshold without splitting score ties."""
    if not scores:
        raise ValueError("Escalation fitting requires at least one training case")
    allowed = int(CAP * len(scores))
    usable = sorted(score for score in scores if score is not None)
    forced = len(scores) - len(usable)
    result = {
        "training_rows": len(scores),
        "training_forced_fallback": forced,
        "training_allowed_fallback": allowed,
    }
    if forced > allowed:
        return result | {
            "feasible": False,
            "threshold_inclusive": None,
            "training_fallback_rows": None,
        }
    threshold = usable[len(scores) - allowed - 1]
    return result | {
        "feasible": True,
        "threshold_inclusive": threshold,
        "training_fallback_rows": forced + sum(score > threshold for score in usable),
    }


def fit_operating_points(models):
    fits = {}
    global_gates = {}
    for panel in PANELS:
        pooled = []
        for model, rows in models.items():
            perturbed = [
                row for row in rows if row["panel"] == panel and row["source_file"] != "clean.jsonl"
            ]
            eligible = [row for row in perturbed if row["score"] is not None]
            scores = [row["score"] for row in eligible]
            labels = [row["error"] for row in eligible]
            parameters = calibration.fit(scores, labels)
            gate_scores = [row["score"] if row["has_usable_call"] else None for row in perturbed]
            pooled.extend(
                calibration.predict(parameters, score) if score is not None else None
                for score in gate_scores
            )
            fits.setdefault(model, {})[panel] = {
                "training_rows_with_nll": len(eligible),
                "training_reference_errors_with_nll": sum(labels),
                "training_group_count_with_nll": len(
                    {(row["benchmark"], row["canonical_base_id"]) for row in eligible}
                ),
                "training_data_sha256": score_full.sha(score_full.canonical(eligible).encode()),
                "calibration": parameters,
                "model_specific_mean_nll_gate": fit_cap(gate_scores),
            }
        global_gates[panel] = fit_cap(pooled)
    return fits, global_gates


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for model in MODELS:
        cli.add_argument(f"--{model}", type=Path, required=True)
    cli.add_argument("--development-export", type=Path, required=True)
    cli.add_argument("--inventory", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    local = REPO / "artifacts/local_development_audits"
    local.mkdir(parents=True, exist_ok=True)
    models = {}
    provenance = {}
    with tempfile.TemporaryDirectory(dir=local, prefix="static-fit-") as stage:
        for model, (scorer, expected) in MODELS.items():
            print(f"Replaying and scoring {model}", flush=True)
            models[model], provenance[model] = recover_rows(
                scorer,
                getattr(args, model),
                args.development_export,
                args.inventory,
                Path(stage) / model,
                expected,
            )
    identities = [
        {(row["case_key"], row["panel"], row["source_file"]) for row in rows}
        for rows in models.values()
    ]
    if any(keys != identities[0] for keys in identities[1:]):
        raise ValueError("Models have different development cohorts")
    fits, global_gates = fit_operating_points(models)
    calibration_path = Path(calibration.__file__).resolve()
    result = {
        "version": "uqroute-static-operating-points-v1",
        "status": "development_fit_pending_shared_protocol_approval",
        "held_out_content_used": False,
        "split_sha256": "688c1013d8fe9d5c1b454d14d4cbe215659e48adc7bdfd63175580e83e2eb0db",
        "training_population": "constructed_perturbed_primary_development_rows_separated_by_panel",
        "calibration_method": "nonnegative_slope_ridge_logistic_log1p_mean_nll",
        "calibration_source_sha256_lf": score_full.sha(
            calibration_path.read_bytes().replace(b"\r\n", b"\n")
        ),
        "high_confidence_correctness_threshold_proposed": 0.90,
        "routing_training_cap": float(CAP),
        "routing_rule": (
            "known unusable or no NLL escalates; otherwise accept on score <= threshold. "
            "Unknown submission terminal."
        ),
        "global_score": "model-and-panel calibrated probability of reference error",
        "global_calibrated_error_probability_gates_by_panel": global_gates,
        "model_fits": fits,
        "source_archive_provenance": provenance,
    }
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
