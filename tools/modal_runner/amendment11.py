"""Amendment 11: Pair A's fallback re-plans the faulted step without the small model's call.

Registered in docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_11_REPLAN_FALLBACK.md (tag
prereg-amendment-11). Pair A's models, profiles, sampling, server, frozen transient fault setting
and frozen cutoffs are unchanged, and the cutoffs are not refitted. The small model's first calls
and retries are copied from the saved Pair A run after checksum verification and read with no
server, so no small-model request can be sent. Only the fallback is served: one `replan` request
per case with the first-call messages (no small-model call, error or retry), reused as the
fallback's call in all four transient faults. Only the faulted turn is scored.

The development stage is the registered pipeline check: it stops the amendment only if the server
fails, a copied small-model call is missing, or more than half of the `replan` responses are
unparsed; no setting depends on its success rates.
"""

import shutil
from subprocess import check_output
from time import monotonic

from tools.bfcl_recovery_v1 import amendment2_smoke as smoke
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.experiment import first_messages, matched_random
from tools.bfcl_recovery_v1.simulator import RECOVERABLE, digest, load_panel

from .dev_budget import CollectionStopped, DevBudget
from .dev_collection import GENERATION, PANEL, WHEEL_NAME, serving
from .dev_plan import load_pair, verified_digest
from .dev_records import (
    DevLedger,
    EvalLedger,
    archive_empty_incompatible_attempt,
    validate_case_ids,
)
from .eval_plan import EVIDENCE as AMENDMENT6
from .eval_plan import frozen_cutoffs
from .n1_collection import seed_shared_initials

STUDY = "amendment11_replan_fallback_v1"
ARM = "original"
SOURCE_ARM = "A.BFCL.original"
FAULTS = RECOVERABLE
SETTING = "transient"
ROLE = "fallback"
PREREG_TAG = "prereg-amendment-11"
REGISTRATION = "docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_11_REPLAN_FALLBACK.md"
CONFIG = run.ROOT / "config/amendment11_replan_fallback_v1.json"
EVIDENCE = run.ROOT / "docs/evidence/amendment11"
ALLOCATION = EVIDENCE / "allocation.json"
DEV_SUMMARY = EVIDENCE / "dev/run-summary.json"
STAGES = {
    "development": ("frozen_development_case_ids", "dev"),
    "evaluation": ("frozen_evaluation_case_ids", "eval"),
}
UNPARSED_STOP = 0.5
FROZEN_PATHS = [
    REGISTRATION,
    "config/amendment11_replan_fallback_v1.json",
    "tools/bfcl_recovery_v1/simulator.py",
    "tools/bfcl_recovery_v1/experiment.py",
    "docs/evidence/amendment6/cutoff",
    "docs/evidence/amendment6/dev/A",
    "docs/evidence/amendment6/eval/A",
]


def replan_key(case_id):
    return f"{SETTING}/replan/{case_id}/fresh/{ARM}"


def a11_plan(evidence=AMENDMENT6):
    """Pair A's frozen plan and cutoff with a projection for the replan requests only."""
    config = run.read(CONFIG)
    if (
        config["pair"] != "A"
        or config["condition"]["name"] != "replan"
        or tuple(config["faults"]) != FAULTS
        or config["cutoffs"] != {"source": "freeze-cutoff-pair-a", "refit": False}
    ):
        raise ValueError("The Amendment 11 configuration differs from the registration.")
    plan = load_pair("A")
    frozen = frozen_cutoffs("A", plan, evidence)
    if frozen["bfcl_setting"] != SETTING:
        raise ValueError("Amendment 11 needs Pair A's frozen transient setting.")
    split = run.read(PANEL)["split"]
    report = run.read(
        run.ROOT / "docs/evidence/amendment4/smoke" / f"{plan['models'][ROLE]}-smoke.json"
    )
    requests, projected = {}, {}
    for stage, (key, _) in STAGES.items():
        requests[stage] = {ROLE: len(split[key])}  # one replan request per case
        projected[stage] = {ROLE: smoke.projected_seconds_for(
            report["probes"], requests[stage][ROLE], report["startup_seconds"],
            smoke.MODAL_GPU, rule="v6",
        )}
    return {
        "pair": "A", "arm": ARM, "source_arm": SOURCE_ARM, "faults": list(FAULTS),
        "condition": "replan", "models": plan["models"], "profiles": plan["profiles"],
        "preflight_sha256": plan["preflight_sha256"], "setting": SETTING,
        "cutoff": frozen["cutoffs"][SOURCE_ARM],
        "cutoff_sha256": frozen["cutoff_sha256s"][SOURCE_ARM],
        "dev_run_manifest_sha256": frozen["dev_run_manifest_sha256"],
        "planned_requests": requests, "projected_seconds": projected,
        "total_projected_seconds": sum(sum(roles.values()) for roles in projected.values()),
        "freeze_tag": PREREG_TAG,
    }


def check_allocation(plan, path=ALLOCATION):
    """Run only if the recorded remaining Modal budget covers both stages."""
    if not path.is_file():
        raise ValueError(
            "Record the remaining Modal budget in docs/evidence/amendment11/allocation.json first."
        )
    verified_digest(path)
    allocation = run.read(path)
    remaining = allocation.get("modal_remaining_quota_seconds")
    if type(remaining) is not int or not str(allocation.get("availability_evidence", "")).strip():
        raise ValueError(
            "The Amendment 11 allocation needs integer remaining seconds and evidence."
        )
    if remaining < plan["total_projected_seconds"]:
        raise ValueError("The remaining budget does not cover Amendment 11; it stops.")
    return allocation


def check_dev_complete(path=DEV_SUMMARY):
    """The held-out run needs the committed development check to have passed."""
    verified_digest(path)
    summary = run.read(path)
    if summary["study"] != STUDY or summary["split"] != "development":
        raise ValueError("The committed Amendment 11 development summary is not this study's.")
    if summary["status"] != "complete":
        raise ValueError(f"The Amendment 11 development check did not pass: {summary['status']}.")
    return summary


def check_seed_source(source, committed):
    """The saved Pair A run on the volume must be the committed one."""
    if digest((source / "manifest.json").read_bytes()) != verified_digest(committed):
        raise ValueError("The seed run differs from the committed Pair A run.")


def seed_small_retries(source, output, case_ids):
    """Copy Pair A's saved small-model retries (verified) for the original arm."""
    copied = 0
    for case_id in case_ids:
        for fault in FAULTS:
            for policy in ("standard", "hybrid"):
                name = f"calls/{SETTING}/small/{case_id}/{fault}/{ARM}/{policy}.json"
                origin, target = source / name, output / name
                if target.exists() or not origin.is_file():
                    continue
                verified_digest(origin)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(origin, target)
                shutil.copyfile(origin.with_suffix(".json.sha256"),
                                target.with_suffix(".json.sha256"))
                copied += 1
    return copied


def replan_records(replans, small):
    """The replan call stands in for the fallback's call in every small-retry slot of its case."""
    return {key: replans[key[0]] for key in small}


def checks(replans, small, fallback):
    """Registered stop share and the one-call-per-case construction."""
    unparsed = sum(r["action"] is None for r in replans.values())
    reused = all(fallback[key] is replans[key[0]] for key in fallback)
    return {
        "replan": {"requests": len(replans), "unparsed": unparsed},
        "small_retries_copied": len(small),
        "construction": {"one_replan_per_case_reused": reused, "valid": reused},
        "stop": bool(replans) and unparsed / len(replans) > UNPARSED_STOP,
    }


def collect(stage, plan, inputs, output, *, source, image, revision, commit, verify_weights,
            started, tag_commit):
    if stage not in STAGES:
        raise ValueError("Unknown Amendment 11 stage.")
    generation = run.read(GENERATION)["single_sample"] | {
        "temperature": smoke.SAMPLING["temperature"]
    }
    split = run.read(PANEL)["split"]
    dev_ids = set(split["frozen_development_case_ids"])
    eval_ids = set(split["frozen_evaluation_case_ids"])
    allowed, excluded = (dev_ids, eval_ids) if stage == "development" else (eval_ids, dev_ids)
    wheel = inputs / WHEEL_NAME
    panel, cases = load_panel(PANEL, wheel, run.PANEL_SHA, stage)
    case_ids = [case.case_id for case in cases]
    validate_case_ids(case_ids, allowed, excluded, stage=stage)
    if case_ids != split[STAGES[stage][0]]:
        raise ValueError(f"Amendment 11 {stage} cases differ from the frozen panel.")
    binding = {
        "study": STUDY, "split": stage, "arm": ARM, "faults": list(FAULTS), "plan": plan,
        "case_ids": case_ids, "panel_sha256": run.PANEL_SHA,
        "bfcl_wheel_sha256": digest(wheel.read_bytes()), "image": image,
        "sampling": smoke.SAMPLING, "freeze_commit": tag_commit, "project_revision": revision,
    }
    archive_empty_incompatible_attempt(output, binding)
    budget = DevBudget(output / "gpu-budget.json", sum(plan["projected_seconds"][stage].values()),
                       commit, started=started)
    ledger_type = DevLedger if stage == "development" else EvalLedger
    ledger = ledger_type(output, budget, binding, {"bfcl": (allowed, excluded)})
    binding_sha = verified_digest(output / "manifest.json")
    seed_shared_initials(source, output, case_ids)
    seed_small_retries(source, output, case_ids)
    summary_path = output / "run-summary.json"
    if summary_path.exists():
        verified_digest(summary_path)
        if run.read(summary_path)["status"] == "complete":
            return run.read(summary_path)

    software, failures, outputs = {}, [], {}
    status = "failed"
    started_collection = monotonic()
    try:
        budget.check()
        hardware = smoke.check_runtime(plan["models"][ROLE], smoke.MODAL_GPU)
        software = smoke.runtime_versions() | {"hardware": hardware}
        software["git"] = check_output(["git", "--version"], text=True).strip()
        run.preflight(cases, stage)
        study = run.Development(panel, cases, ledger, generation, arms=(ARM,), faults=FAULTS,
                                terminal=False)
        study.profiles = plan["profiles"]
        cutoffs = {ARM: {gate: {"cutoff": value} for gate, value in plan["cutoff"].items()}}
        # Copied calls only: with no server a missing small-model call raises and stops the run.
        initials = study.initials()
        small = study.candidates(SETTING, initials, "small")
        with serving(plan, ROLE, f"{SETTING}-a11-replan", generation, output, budget,
                     verify_weights) as request:
            replans = {case.case_id: study.ask(replan_key(case.case_id), ROLE,
                                               first_messages(case), request)
                       for case in cases}
        fallback = replan_records(replans, small)
        rows, _ = study.score_frozen(SETTING, initials, small, fallback, cutoffs)
        matched_random(rows)
        outputs[f"{SETTING}-rows.json"] = rows
        outputs["checks.json"] = check = checks(replans, small, fallback)
        for name, value in outputs.items():
            run.write_evidence(output / name, value)
        if not check["construction"]["valid"]:
            status = "invalid: a replan response was not reused for its case"
        elif check["stop"]:
            status = "stopped: more than half of the replan responses were unparsed"
        else:
            status = "complete"
    except CollectionStopped as stop:
        status = str(stop)
    except FileNotFoundError as missing:
        status = f"stopped: a copied small-model call is missing ({missing})"
        failures.append({"type": "FileNotFoundError", "message": str(missing)})
    except Exception as error:
        failures.append({"type": type(error).__name__, "message": str(error)})
        raise
    finally:
        record = {
            "study": STUDY, "split": stage, "arm": ARM, "faults": list(FAULTS), "status": status,
            "run_manifest_sha256": binding_sha,
            "request_counts_this_invocation": dict(ledger.counts),
            "saved_requests": sum(1 for _ in (output / "calls").rglob("*.json")),
            "gpu_seconds_cumulative": budget.seconds, "budget_limit_seconds": budget.limit,
            "planned_requests": plan["planned_requests"][stage],
            "projected_seconds": plan["projected_seconds"][stage],
            "collection_seconds_this_invocation": monotonic() - started_collection,
            "software": software, "image": image, "project_revision": revision,
            "failures": failures,
            "output_sha256s": {
                name: verified_digest(output / name)
                for name in outputs if (output / name).is_file()
            },
        }
        run.write_evidence(summary_path, record)
        budget.checkpoint(force=True, status=status)
    return record
