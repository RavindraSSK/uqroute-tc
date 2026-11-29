"""Compare paired Kaggle FP16 and archived L4 BF16 development outcomes."""

from __future__ import annotations

import argparse
import ast
import base64
import io
import statistics
import tempfile
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

from tools.development_audits.full_development_scoring_v1 import score_full as evidence
from tools.development_audits.static_operating_points_v1.fit import MODELS, REBUILT
from tools.held_out_evaluation_v1.execution import replay
from tools.held_out_evaluation_v1.plan import STATIC_FIT, load_frozen
from tools.held_out_evaluation_v1.score_static import extract_verified, score_row, verify_sessions
from tools.held_out_evaluation_v1.t4_development_pilot import MODEL_KEYS, SCOPE, load_pilot


def read_pilot_plan(notebook, model_key, out):
    doc = evidence.loads(evidence.regular(notebook))
    source = next("".join(cell["source"]) for cell in doc["cells"] if cell["id"] == "collect")
    definitions = {
        node.targets[0].id: ast.literal_eval(node.value) for node in ast.parse(source).body[:3]
    }
    raw = base64.b64decode(definitions["BUNDLE"], validate=True)
    if evidence.sha(raw) != definitions["BUNDLE_SHA"]:
        raise ValueError("Pilot notebook bundle SHA differs")
    out.mkdir()
    with ZipFile(io.BytesIO(raw)) as notebook_bundle:
        for name in ("manifest.json", "requests.json"):
            (out / name).write_bytes(notebook_bundle.read(f"pilot/{model_key}/{name}"))
    return definitions["MANIFESTS"][model_key]


def compare(notebook, key, archive, baseline_path, references, inventory):
    config, _, _, _, _, workflow, frozen, parser, scorer = load_frozen()
    fits = evidence.loads(
        evidence.checked(STATIC_FIT, config["static_operating_points_sha256"], {})
    )
    policy = MODELS[key][0].policy()
    baseline_bytes = evidence.checked(baseline_path, policy["archive_sha256"], {})
    refs, _ = evidence.development_inputs(references, inventory, policy | REBUILT, {})
    with tempfile.TemporaryDirectory(prefix="t4-pilot-") as directory:
        stage = Path(directory)
        plan = stage / "plan"
        manifest_sha = read_pilot_plan(notebook, key, plan)
        manifest, rows, model, generation, protocol = load_pilot(plan, manifest_sha)
        if (
            manifest["model_key"] != key
            or manifest["reference_archive_sha256"] != policy["archive_sha256"]
        ):
            raise ValueError("Pilot and archived development pairing differ")
        imported = stage / "imported"
        files = extract_verified(archive, imported, key, stage="pilot")
        states = replay(imported / "pilot" / key, rows, manifest_sha)
        sessions = verify_sessions(
            imported,
            key,
            manifest_sha,
            model,
            generation,
            protocol,
            states,
            stage="pilot",
            gpu="T4",
            tensor_parallel_size=2 if key == "qwen7b" else 1,
            scope=SCOPE,
        )
        comparisons = []
        details = Counter(outcome for outcome, _, _ in states.values())
        with ZipFile(io.BytesIO(baseline_bytes)) as prior:
            prior_rows = evidence.unique_index(evidence.loads(prior.read("prepared/requests.json")))
            for row in rows:
                case = row["case_key"]
                if prior_rows[case] != row:
                    raise ValueError("Development request body differs")
                candidate = states[case]
                if candidate[0] != "returned":
                    continue
                response_file = f"run/cases/{evidence.sha(case.encode())}/http_response.bin"
                baseline = prior.read(response_file)
                if evidence.sha(baseline) != policy["evidence_file_sha256"][response_file]:
                    raise ValueError("Archived BF16 response digest differs")
                prior_result = score_row(
                    row, refs[case], ("returned", baseline, None), workflow, frozen, parser, scorer
                )
                new_result = score_row(row, refs[case], candidate, workflow, frozen, parser, scorer)
                (prior_choice,) = evidence.loads(baseline)["choices"]
                (new_choice,) = evidence.loads(candidate[1])["choices"]
                prior_text = prior_choice["message"]["content"]
                new_text = new_choice["message"]["content"]
                keys = [
                    frozen["parse"](s, row["benchmark"]).key if isinstance(s, str) else None
                    for s in (prior_text, new_text)
                ]
                prior_nll, new_nll = prior_result["mean_token_nll"], new_result["mean_token_nll"]
                pair = {
                    "case_key": case,
                    "panel": new_result["panel"],
                    "same_text": prior_text == new_text,
                    "same_canonical_call": keys[0] == keys[1],
                    "same_correctness": prior_result["official_score"] is not None
                    and new_result["official_score"] is not None
                    and prior_result["official_score"]["correct"]
                    == new_result["official_score"]["correct"],
                    "bf16_nll": prior_nll,
                    "fp16_nll": new_nll,
                    "same_nll_eligibility": (prior_nll is None) == (new_nll is None),
                }
                if row["source_file"] != "clean.jsonl":
                    gate = fits["model_fits"][key][pair["panel"]]["model_specific_mean_nll_gate"]
                    decisions = [
                        r["mean_token_nll"] is not None
                        and r["canonical_call_usable"]
                        and r["mean_token_nll"] <= gate["threshold_inclusive"]
                        for r in (prior_result, new_result)
                    ]
                    pair["same_gate_decision"] = decisions[0] == decisions[1]
                comparisons.append(pair)
    deltas = [
        abs(r["fp16_nll"] - r["bf16_nll"])
        for r in comparisons
        if r["fp16_nll"] is not None and r["bf16_nll"] is not None
    ]
    return {
        "model": key,
        "scope": SCOPE,
        "verified_files": files,
        "verified_sessions": sessions,
        "request_counts": dict(details),
        "paired_rows": len(comparisons),
        "agreement": {
            k: sum(r.get(k, False) for r in comparisons)
            for k in (
                "same_text",
                "same_canonical_call",
                "same_correctness",
                "same_nll_eligibility",
                "same_gate_decision",
            )
        },
        "perturbed_gate_rows": sum("same_gate_decision" in r for r in comparisons),
        "paired_nll_rows": len(deltas),
        "median_absolute_nll_delta": statistics.median(deltas) if deltas else None,
        "max_absolute_nll_delta": max(deltas, default=None),
        "cases": comparisons,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--notebook", type=Path, required=True)
    cli.add_argument("--model", choices=MODEL_KEYS, required=True)
    cli.add_argument("--archive", type=Path, required=True)
    cli.add_argument("--bf16-baseline", type=Path, required=True)
    cli.add_argument("--development-references", type=Path, required=True)
    cli.add_argument("--development-inventory", type=Path, required=True)
    args = cli.parse_args()
    result = compare(
        args.notebook,
        args.model,
        args.archive,
        args.bf16_baseline,
        args.development_references,
        args.development_inventory,
    )
    print(evidence.canonical(result))


if __name__ == "__main__":
    main()
