"""Amendment 10: an unstated interface change (`interface_change_unstated`), Pair A, BFCL.

Registered in docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_10_UNSTATED_CHANGE.md (tag
prereg-amendment-10). The runner is Amendment 9's with this fault. Pair A's models, profiles,
sampling, servers, frozen fault setting and frozen cutoffs are unchanged, and the cutoffs are not
refitted. Initial calls are copied from the saved Pair A runs after checksum verification. Only the
`interface_change_unstated` retries are sent, for the original error-text arm, and only the
faulted turn is scored (no continuation requests).

Both stages use the frozen cutoff. The development stage is the registered pipeline check: it
stops the amendment only if a server fails or more than half of the small or fallback retries are
unparsed, and no setting depends on its success rates.
"""

from subprocess import check_output
from time import monotonic

from tools.bfcl_recovery_v1 import amendment2_smoke as smoke
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.experiment import matched_random
from tools.bfcl_recovery_v1.simulator import UNSTATED, digest, inject, load_panel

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

STUDY = "amendment10_unstated_change_v1"
ARM = "original"
SOURCE_ARM = "A.BFCL.original"
FAULT = UNSTATED
ROLES = ("small", "fallback")
PREREG_TAG = "prereg-amendment-10"
REGISTRATION = "docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_10_UNSTATED_CHANGE.md"
CONFIG = run.ROOT / "config/amendment10_unstated_change_v1.json"
EVIDENCE = run.ROOT / "docs/evidence/amendment10"
ALLOCATION = EVIDENCE / "allocation.json"
DEV_SUMMARY = EVIDENCE / "dev/run-summary.json"
STAGES = {
    "development": ("frozen_development_case_ids", "dev"),
    "evaluation": ("frozen_evaluation_case_ids", "eval"),
}
UNPARSED_STOP = 0.5
FROZEN_PATHS = [
    REGISTRATION,
    "config/amendment10_unstated_change_v1.json",
    "tools/bfcl_recovery_v1/simulator.py",
    "tools/bfcl_recovery_v1/experiment.py",
    "docs/evidence/amendment6/cutoff",
    "docs/evidence/amendment6/dev/A",
    "docs/evidence/amendment6/eval/A",
]


def a10_plan(evidence=AMENDMENT6):
    """Pair A's frozen plan and cutoff with a request projection for the new fault only."""
    config = run.read(CONFIG)
    if (
        config["pair"] != "A"
        or config["fault"]["name"] != FAULT
        or config["cutoffs"] != {"source": "freeze-cutoff-pair-a", "refit": False}
    ):
        raise ValueError("The Amendment 10 configuration differs from the registration.")
    plan = load_pair("A")
    frozen = frozen_cutoffs("A", plan, evidence)
    split = run.read(PANEL)["split"]
    requests, projected = {}, {}
    for stage, (key, _) in STAGES.items():
        cases = len(split[key])
        requests[stage], projected[stage] = {}, {}
        for role in ROLES:
            report = run.read(
                run.ROOT / "docs/evidence/amendment4/smoke" / f"{plan['models'][role]}-smoke.json"
            )
            # Upper bound: one standard and one repair + gate retry per case; no continuation.
            requests[stage][role] = 2 * cases
            projected[stage][role] = smoke.projected_seconds_for(
                report["probes"], requests[stage][role], report["startup_seconds"],
                smoke.MODAL_GPU, rule="v6",
            )
    return {
        "pair": "A", "arm": ARM, "source_arm": SOURCE_ARM, "fault": FAULT,
        "models": plan["models"], "profiles": plan["profiles"],
        "preflight_sha256": plan["preflight_sha256"], "setting": frozen["bfcl_setting"],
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
            "Record the remaining Modal budget in docs/evidence/amendment10/allocation.json first."
        )
    verified_digest(path)
    allocation = run.read(path)
    remaining = allocation.get("modal_remaining_quota_seconds")
    if type(remaining) is not int or not str(allocation.get("availability_evidence", "")).strip():
        raise ValueError(
            "The Amendment 10 allocation needs integer remaining seconds and evidence."
        )
    if remaining < plan["total_projected_seconds"]:
        raise ValueError("The remaining budget does not cover Amendment 10; it stops.")
    return allocation


def check_dev_complete(path=DEV_SUMMARY):
    """The held-out run needs the committed development check to have passed."""
    verified_digest(path)
    summary = run.read(path)
    if summary["study"] != STUDY or summary["split"] != "development":
        raise ValueError("The committed Amendment 10 development summary is not this study's.")
    if summary["status"] != "complete":
        raise ValueError(f"The Amendment 10 development check did not pass: {summary['status']}.")
    return summary


def check_seed_source(source, committed):
    """The saved Pair A run on the volume must be the committed one."""
    if digest((source / "manifest.json").read_bytes()) != verified_digest(committed):
        raise ValueError("The seed run differs from the committed Pair A run.")


def checks(cases, initials, small, fallback, setting, seed):
    """Construction check (every re-send fails) and the registered unparsed-retry shares."""
    exposed, resend_passed = 0, []
    for case in cases:
        initial = initials[case.case_id]["action"]
        episode = inject(case, initial, FAULT, seed, setting) if initial is not None else None
        if episode is None:
            continue
        exposed += 1
        if "error" not in episode.recover(initial):
            resend_passed.append(case.case_id)
    unparsed = {}
    for role, records in (("small", small), ("fallback", fallback)):
        standard = [r for (_, _, _, policy), r in records.items() if policy == "standard"]
        unparsed[role] = {
            "retries": len(standard),
            "unparsed": sum(r["action"] is None for r in standard),
        }
    return {
        "exposed": exposed,
        "construction": {"resend_passed": resend_passed, "valid": not resend_passed},
        "unparsed": unparsed,
        "stop": any(
            v["retries"] and v["unparsed"] / v["retries"] > UNPARSED_STOP for v in unparsed.values()
        ),
    }


def collect(stage, plan, inputs, output, *, source, image, revision, commit, verify_weights,
            started, tag_commit):
    if stage not in STAGES:
        raise ValueError("Unknown Amendment 10 stage.")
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
        raise ValueError(f"Amendment 10 {stage} cases differ from the frozen panel.")
    binding = {
        "study": STUDY, "split": stage, "arm": ARM, "fault": FAULT, "plan": plan,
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
    summary_path = output / "run-summary.json"
    if summary_path.exists():
        verified_digest(summary_path)
        if run.read(summary_path)["status"] == "complete":
            return run.read(summary_path)

    def serve(role, phase):
        return serving(plan, role, phase, generation, output, budget, verify_weights)

    software, failures, outputs = {}, [], {}
    status, setting = "failed", plan["setting"]
    started_collection = monotonic()
    try:
        budget.check()
        hardware = smoke.check_runtime(plan["models"]["small"], smoke.MODAL_GPU)
        software = smoke.runtime_versions() | {"hardware": hardware}
        software["git"] = check_output(["git", "--version"], text=True).strip()
        run.preflight(cases, stage)
        study = run.Development(panel, cases, ledger, generation, arms=(ARM,), faults=(FAULT,),
                                terminal=False)
        study.profiles = plan["profiles"]
        cutoffs = {ARM: {gate: {"cutoff": value} for gate, value in plan["cutoff"].items()}}
        with serve("small", f"{setting}-a10-small") as request:
            initials = study.initials(request)
            small = study.candidates(setting, initials, "small", request)
        with serve("fallback", f"{setting}-a10-fallback") as request:
            fallback = study.candidates(setting, initials, "fallback", request)
        rows, _ = study.score_frozen(setting, initials, small, fallback, cutoffs)
        matched_random(rows)
        outputs[f"{setting}-rows.json"] = rows
        outputs["checks.json"] = check = checks(cases, initials, small, fallback, setting,
                                                study.seed)
        for name, value in outputs.items():
            run.write_evidence(output / name, value)
        if not check["construction"]["valid"]:
            status = "invalid: a re-send of the first call passed"
        elif check["stop"]:
            status = "stopped: more than half of the retries were unparsed"
        else:
            status = "complete"
    except CollectionStopped as stop:
        status = str(stop)
    except Exception as error:
        failures.append({"type": type(error).__name__, "message": str(error)})
        raise
    finally:
        record = {
            "study": STUDY, "split": stage, "arm": ARM, "fault": FAULT, "status": status,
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
