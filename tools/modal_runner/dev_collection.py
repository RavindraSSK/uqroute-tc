"""Orchestrate development using the registered BFCL and ToolMisuseBench pipelines."""

from contextlib import ExitStack, contextmanager
from subprocess import check_output
from time import monotonic

from tools.bfcl_recovery_v1 import amendment2_smoke as smoke, run
from tools.bfcl_recovery_v1.client import model_server, recovery_request
from tools.bfcl_recovery_v1.experiment import matched_random, saturation
from tools.bfcl_recovery_v1.simulator import digest, load_dev

from .dev_budget import CollectionStopped, DevBudget
from .dev_plan import verified_digest
from .dev_records import DevLedger, archive_empty_incompatible_attempt, validate_case_ids
from .toolmisuse_dev import (
    EVALUATOR_REVISION, NOTEBOOK_SHA256, collect_original, development_tasks, toolmisuse_ids,
)

WHEEL_NAME = "bfcl_eval-2026.3.23-py3-none-any.whl"
PANEL = run.ROOT / "config/bfcl_multiturn_panel_v1.json"
GENERATION = run.ROOT / "docs/config/task1_single_sample_v1.json"


@contextmanager
def serving(plan, role, phase, generation, output, budget, verify_weights):
    profile = plan["profiles"][role]
    model = plan["models"][role]
    options = {"chat_template_kwargs": {"enable_thinking": False}} if model.startswith("qwen") else {}
    with ExitStack() as stack:
        endpoint = None

        def infer(messages):
            nonlocal endpoint
            budget.check()
            if endpoint is None:
                verify_weights(model)
                endpoint = stack.enter_context(model_server(
                    run.ROOT, output, phase, profile, generation, 1, 8792,
                    gpu=smoke.MODAL_GPU, budget_check=budget.check,
                ))
                budget.check()
            return recovery_request(endpoint, profile, messages, generation, request_options=options)

        yield infer


def collect_phases(dev, serve, toolmisuse):
    toolmisuse_retries = None
    for setting in run.PHASES:
        with serve("small", f"{setting}-small") as request:
            initials = dev.initials(request)
            small = dev.candidates(setting, initials, "small", request)
            if setting == run.PHASES[0] and toolmisuse is not None:
                study, tasks = toolmisuse
                toolmisuse_retries = collect_original(
                    study, tasks, dev.ledger, dev.profiles["small"], request,
                )
        with serve("fallback", f"{setting}-fallback") as request:
            fallback = dev.candidates(setting, initials, "fallback", request)
        rows, cutoffs = dev.score(setting, initials, small, fallback)
        with serve("small", f"{setting}-continuation") as request:
            dev.secondary(setting, initials, rows, request)
        matched_random(rows)
        dev.ledger.write(dev.ledger.output / f"{setting}-rows.json", rows)
        sats = {arm: row for arm, row in saturation(rows).items() if arm in cutoffs}
        decision = run.development_decision(setting, sats, cutoffs)
        if decision != "switch_to_persistent":
            return setting, decision, dev.cutoff_inputs(small), toolmisuse_retries
    raise RuntimeError("Development ended without a final decision.")


def collect_development(plan, inputs, output, *, image, revision, commit, verify_weights, started):
    generation = run.read(GENERATION)["single_sample"] | {"temperature": smoke.SAMPLING["temperature"]}
    if generation["server"]["max_model_len"] != 8192:
        raise ValueError("The development context length differs from the registered smoke.")
    wheel = inputs / WHEEL_NAME
    panel, cases = load_dev(PANEL, wheel, run.PANEL_SHA)
    split = panel["split"]
    registered = (set(split["frozen_development_case_ids"]), set(split["frozen_evaluation_case_ids"]))
    case_ids = [case.case_id for case in cases]
    validate_case_ids(case_ids, *registered)
    if case_ids != split["frozen_development_case_ids"]:
        raise ValueError("BFCL development cases differ from the registered panel order.")
    partitions = {"bfcl": registered}
    toolmisuse_arm = "A.ToolMisuseBench.original"
    if toolmisuse_arm in plan["arms"]:
        partitions["toolmisusebench"] = toolmisuse_ids()
    binding = {
        "split": "development", "plan": plan, "case_ids": case_ids,
        "panel_sha256": run.PANEL_SHA, "bfcl_wheel_sha256": digest(wheel.read_bytes()),
        "project_revision": revision, "image": image, "sampling": smoke.SAMPLING,
        "toolmisusebench": {
            "notebook_sha256": NOTEBOOK_SHA256, "evaluator_revision": EVALUATOR_REVISION,
            "development_ids": sorted(partitions["toolmisusebench"][0]),
        } if toolmisuse_arm in plan["arms"] else None,
    }
    archive_empty_incompatible_attempt(output, binding)
    budget = DevBudget(output / "gpu-budget.json", sum(plan["dev_projected_seconds"].values()), commit,
                       started=started)
    ledger = DevLedger(output, budget, binding, partitions)
    binding_sha = verified_digest(output / "manifest.json")
    summary = output / "run-summary.json"
    if summary.exists():
        verified_digest(summary)
        existing = run.read(summary)
        if existing["status"] == "complete":
            return existing
    arm_hashes, software, failures = {}, {}, []
    status = "failed"
    started_collection = monotonic()
    try:
        budget.check()
        hardware = smoke.check_runtime(plan["models"]["small"], smoke.MODAL_GPU)
        software = smoke.runtime_versions() | {"hardware": hardware}
        software["git"] = check_output(["git", "--version"], text=True).strip()
        run.preflight(cases)
        with ExitStack() as stack:
            toolmisuse = (stack.enter_context(development_tasks(inputs))
                          if toolmisuse_arm in plan["arms"] else None)
            if toolmisuse is not None:
                validate_case_ids([task.task_id for task in toolmisuse[1]], *partitions["toolmisusebench"])
            prompt_arms = tuple(smoke.REGISTERED_ARMS[arm][2] for arm in plan["arms"]
                                if smoke.REGISTERED_ARMS[arm][1] == "bfcl")
            dev = run.Development(panel, cases, ledger, generation, arms=prompt_arms)
            dev.profiles = plan["profiles"]

            def serve(role, stage):
                return serving(plan, role, stage, generation, output, budget, verify_weights)

            setting, decision, cutoff_inputs, retries = collect_phases(dev, serve, toolmisuse)
            for arm in plan["arms"]:
                if arm == toolmisuse_arm:
                    gate = run.fit_cutoff(retries, dev.fraction)
                    arm_setting, inputs_for_arm = "original", {"gate": retries}
                    arm_decision = ("development_complete" if gate["cutoff"] is not None
                                    else "stop_insufficient_scored_development")
                else:
                    arm_setting, arm_decision = setting, decision
                    inputs_for_arm = cutoff_inputs[smoke.REGISTERED_ARMS[arm][2]]
                path = output / "arms" / f"{arm}.json"
                run.write_evidence(path, ledger.arm_records(
                    arm, arm_setting, inputs_for_arm, arm_decision,
                ))
                arm_hashes[arm] = verified_digest(path)
        status = "complete"
    except CollectionStopped as stop:
        status = str(stop)
    except Exception as error:
        failures.append({"type": type(error).__name__, "message": str(error)})
        raise
    finally:
        summary_record = {
            "pair": plan["pair"], "status": status, "run_manifest_sha256": binding_sha,
            "request_counts_this_invocation": dict(ledger.counts),
            "saved_requests": sum(1 for _ in (output / "calls").rglob("*.json")),
            "saved_transport_failures": sum(1 for _ in (output / "infrastructure_failures").rglob("*.json")),
            "gpu_seconds_cumulative": budget.seconds, "budget_limit_seconds": budget.limit,
            "dev_planned_requests": plan["dev_planned_requests"],
            "dev_server_starts": plan["dev_server_starts"],
            "dev_projected_seconds": plan["dev_projected_seconds"],
            "total_projected_seconds": plan["projected_seconds"],
            "collection_seconds_this_invocation": monotonic() - started_collection,
            "software": software, "image": image, "project_revision": revision,
            "failures": failures, "arm_record_sha256s": arm_hashes,
        }
        run.write_evidence(summary, summary_record)
        budget.checkpoint(force=True, status=status)
    return summary_record
