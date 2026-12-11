"""N1 error-message ablation: the `stripped` condition on Pair A, BFCL.

Registered in docs/research_track_v1/N1_ERROR_MESSAGE_ABLATION_PREREG.md (tag prereg-n1).
`original` and `structured` reuse the registered Pair A runs. Only `stripped` sends new
requests, with the same cases, faults, frozen fault setting, sampling, servers and Modal
profile as Pair A. Initial requests are shared with Pair A and are copied, not re-sent.
"""

import shutil
from subprocess import check_output
from time import monotonic

from tools.bfcl_recovery_v1 import amendment2_smoke as smoke, run
from tools.bfcl_recovery_v1.experiment import STRIPPED_FEEDBACK, matched_random, saturation
from tools.bfcl_recovery_v1.simulator import digest, load_panel

from .dev_budget import CollectionStopped, DevBudget
from .dev_collection import GENERATION, PANEL, WHEEL_NAME, serving
from .dev_plan import load_pair, verified_digest
from .dev_records import DevLedger, EvalLedger, archive_empty_incompatible_attempt, validate_case_ids
from .eval_collection import FrozenEvaluation, bfcl_summary
from .eval_plan import EVIDENCE as AMENDMENT6, frozen_cutoffs

ARM = "stripped"
SOURCE_ARM = "A.BFCL.original"  # Request allowance and profiles mirror this registered arm.
CONFIG = run.ROOT / "config/n1_error_message_ablation_v1.json"
EVIDENCE = run.ROOT / "docs/evidence/n1"
CUTOFF = EVIDENCE / "cutoff" / f"{ARM}.json"
ALLOCATION = EVIDENCE / "allocation.json"
PREREG_TAG = "prereg-n1"
FREEZE_TAG = "freeze-cutoff-n1"
STAGES = {"development": "frozen_development_case_ids", "evaluation": "frozen_evaluation_case_ids"}


def n1_plan(evidence=AMENDMENT6):
    """Pair A's frozen profiles and setting, plus the Amendment 6 projection for `stripped`."""
    config = run.read(CONFIG)
    if config["stripped_feedback"] != STRIPPED_FEEDBACK or config["pair"] != "A":
        raise ValueError("The N1 configuration differs from the registered stripped feedback.")
    plan = load_pair("A")
    frozen = frozen_cutoffs("A", plan, evidence)
    split = run.read(PANEL)["split"]
    total_case_settings = len(split["frozen_development_case_ids"]) * 2 + len(split["frozen_evaluation_case_ids"])
    starts = {"small": 2, "fallback": 1}  # small → fallback → small continuation, one frozen setting
    projected, requests = {}, {}
    for stage, key in STAGES.items():
        cases = len(split[key])
        requests[stage], projected[stage] = {}, {}
        for role in ("small", "fallback"):
            report = run.read(run.ROOT / "docs/evidence/amendment4/smoke" / f"{plan['models'][role]}-smoke.json")
            per_case, remainder = divmod(report["binding"]["request_plan"]["arm_requests"][SOURCE_ARM],
                                         total_case_settings)
            if remainder:
                raise ValueError("Uneven registered request allowance for the source arm.")
            requests[stage][role] = per_case * cases
            projected[stage][role] = smoke.projected_seconds_for(
                report["probes"], requests[stage][role], report["startup_seconds"] * starts[role],
                smoke.MODAL_GPU, rule="v6",
            )
    return {
        "pair": "A", "arm": ARM, "source_arm": SOURCE_ARM, "stripped_feedback": STRIPPED_FEEDBACK,
        "models": plan["models"], "profiles": plan["profiles"], "preflight_sha256": plan["preflight_sha256"],
        "setting": frozen["bfcl_setting"], "dev_run_manifest_sha256": frozen["dev_run_manifest_sha256"],
        "planned_requests": requests, "projected_seconds": projected,
        "total_projected_seconds": sum(sum(roles.values()) for roles in projected.values()),
    }


def check_allocation(plan, path=ALLOCATION):
    """The registered budget check: run N1 only if the recorded remaining budget covers it."""
    if not path.is_file():
        raise ValueError("Record the remaining Modal budget in docs/evidence/n1/allocation.json first.")
    verified_digest(path)
    allocation = run.read(path)
    remaining = allocation.get("modal_remaining_quota_seconds")
    pending = allocation.get("pending_registered_seconds")
    if type(remaining) is not int or type(pending) is not int or not str(allocation.get("availability_evidence", "")).strip():
        raise ValueError("The N1 allocation needs integer remaining and pending seconds and evidence.")
    if remaining < pending + plan["total_projected_seconds"]:
        raise ValueError("The remaining budget does not cover pending registered work plus N1; N1 is dropped.")
    return allocation


def frozen_n1_cutoff(path=CUTOFF):
    verified_digest(path)
    record = run.read(path)
    if record["arm"] != ARM or record["split"] != "development" or record["cutoffs"]["gate"]["status"] != "frozen":
        raise ValueError("The N1 stripped cutoff is not frozen.")
    return {gate: value["cutoff"] for gate, value in record["cutoffs"].items()}, digest(path.read_bytes())


def seed_shared_initials(source, output, case_ids):
    """Copy Pair A's saved initial requests (verified) so `stripped` never re-sends them."""
    for case_id in case_ids:
        name = f"calls/initial/{case_id}.json"
        origin, target = source / name, output / name
        if target.exists():
            continue
        verified_digest(origin)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origin, target)
        shutil.copyfile(origin.with_suffix(".json.sha256"), target.with_suffix(".json.sha256"))


def stripped_arm_record(ledger, output, setting, cutoff_inputs, decision):
    records = {}
    for key, path in sorted(ledger.call_paths.items()):
        parts = key.split("/")
        if parts[0] == "initial" or (parts[0] in run.PHASES and (parts[1] == "continuation" or parts[4] == ARM)):
            records[path.relative_to(output).as_posix()] = verified_digest(path)
    return {
        "arm": ARM, "split": "development", "fault_setting": setting, "decision": decision,
        "request_sha256s": records,
        "cutoff_inputs": {gate: [{"action": item["action"], "nll": item["nll"]} for item in values if item is not None]
                          for gate, values in cutoff_inputs.items()},
    }


def collect_n1(stage, plan, inputs, output, *, source, image, revision, commit, verify_weights, started,
               cutoff=None, cutoff_sha256=None, tag_commit=None):
    if stage not in STAGES:
        raise ValueError("Unknown N1 stage.")
    generation = run.read(GENERATION)["single_sample"] | {"temperature": smoke.SAMPLING["temperature"]}
    split = run.read(PANEL)["split"]
    dev_ids, eval_ids = set(split["frozen_development_case_ids"]), set(split["frozen_evaluation_case_ids"])
    allowed, excluded = (dev_ids, eval_ids) if stage == "development" else (eval_ids, dev_ids)
    wheel = inputs / WHEEL_NAME
    panel, cases = load_panel(PANEL, wheel, run.PANEL_SHA, stage)
    case_ids = [case.case_id for case in cases]
    validate_case_ids(case_ids, allowed, excluded, stage=stage)
    if case_ids != split[STAGES[stage]]:
        raise ValueError(f"N1 {stage} cases differ from the frozen panel.")
    if stage == "evaluation" and cutoff is None:
        raise ValueError("N1 evaluation requires the frozen stripped cutoff.")
    binding = {
        "study": "n1_error_message_ablation_v1", "split": stage, "arm": ARM, "plan": plan,
        "case_ids": case_ids, "panel_sha256": run.PANEL_SHA, "bfcl_wheel_sha256": digest(wheel.read_bytes()),
        "image": image, "sampling": smoke.SAMPLING, "cutoff": cutoff, "cutoff_sha256": cutoff_sha256,
        "freeze_commit": tag_commit, "project_revision": revision,
    }
    archive_empty_incompatible_attempt(output, binding)
    limit = sum(plan["projected_seconds"][stage].values())
    budget = DevBudget(output / "gpu-budget.json", limit, commit, started=started)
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
        if stage == "development":
            study = run.Development(panel, cases, ledger, generation, arms=(ARM,))
        else:
            study = FrozenEvaluation(panel, cases, ledger, generation, arms=(ARM,), setting=setting,
                                     cutoffs={ARM: cutoff})
        study.profiles = plan["profiles"]
        with serve("small", f"{setting}-small") as request:
            initials = study.initials(request)
            small = study.candidates(setting, initials, "small", request)
        with serve("fallback", f"{setting}-fallback") as request:
            fallback = study.candidates(setting, initials, "fallback", request)
        rows, cutoffs = study.score(setting, initials, small, fallback)
        with serve("small", f"{setting}-continuation") as request:
            study.secondary(setting, initials, rows, request)
        matched_random(rows)
        outputs[f"{setting}-rows.json"] = rows
        if stage == "development":
            sats = saturation(rows, (ARM,))
            # The setting is frozen from Pair A; a saturation trigger is recorded, not acted on.
            decision = run.development_decision(setting, sats, cutoffs)
            outputs["arms/stripped.json"] = stripped_arm_record(
                ledger, output, setting, study.cutoff_inputs(small)[ARM], decision) | {"saturation": sats[ARM]}
        else:
            outputs["bfcl-summary.json"] = bfcl_summary(rows, study.frozen, panel, cases, (ARM,)) | {
                "arms": [ARM]}
        for name, value in outputs.items():
            run.write_evidence(output / name, value)
        status = "complete"
    except CollectionStopped as stop:
        status = str(stop)
    except Exception as error:
        failures.append({"type": type(error).__name__, "message": str(error)})
        raise
    finally:
        record = {
            "study": "n1_error_message_ablation_v1", "split": stage, "arm": ARM, "status": status,
            "run_manifest_sha256": binding_sha, "request_counts_this_invocation": dict(ledger.counts),
            "saved_requests": sum(1 for _ in (output / "calls").rglob("*.json")),
            "gpu_seconds_cumulative": budget.seconds, "budget_limit_seconds": budget.limit,
            "planned_requests": plan["planned_requests"][stage],
            "projected_seconds": plan["projected_seconds"][stage],
            "collection_seconds_this_invocation": monotonic() - started_collection,
            "software": software, "image": image, "project_revision": revision, "failures": failures,
            "output_sha256s": {name: verified_digest(output / name) for name in outputs if (output / name).is_file()},
        }
        run.write_evidence(summary_path, record)
        budget.checkpoint(force=True, status=status)
    return record
