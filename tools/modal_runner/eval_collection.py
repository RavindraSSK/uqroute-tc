"""Held-out evaluation with frozen development cutoffs, using the registered pipelines.

No threshold is fitted here. BFCL uses the single fault setting frozen in development,
the same small → fallback → small-continuation server order, and the registered scoring.
ToolMisuseBench uses the frozen study's small and fallback records and its analysis.
"""

from contextlib import ExitStack, contextmanager
from subprocess import check_output
from time import monotonic

from tools.bfcl_recovery_v1 import amendment2_smoke as smoke, run
from tools.bfcl_recovery_v1.experiment import matched_random
from tools.bfcl_recovery_v1.simulator import TERMINAL, canonical, digest, load_panel

from .dev_budget import CollectionStopped, DevBudget
from .dev_collection import GENERATION, PANEL, WHEEL_NAME, serving
from .dev_plan import verified_digest
from .dev_records import EvalLedger, archive_empty_incompatible_attempt, validate_case_ids
from .toolmisuse_dev import (
    EVALUATOR_REVISION, NOTEBOOK_SHA256, collect_fallback_evaluation, collect_small_evaluation,
    frozen_tasks, toolmisuse_ids,
)

TOOLMISUSE_ARM = "A.ToolMisuseBench.original"


class FrozenEvaluation(run.Development):
    """Registered BFCL recovery on the held-out panel with development-frozen cutoffs."""

    def __init__(self, panel, cases, ledger, generation, *, arms, cutoffs, setting):
        super().__init__(panel, cases, ledger, generation, arms=arms)
        ids = panel["split"]["frozen_evaluation_case_ids"]
        if [case.case_id for case in cases] != ids or set(ids) & set(panel["split"]["frozen_development_case_ids"]):
            raise ValueError("BFCL evaluation cases differ from the frozen held-out panel.")
        if setting not in run.PHASES:
            raise ValueError("Unknown frozen BFCL fault setting.")
        # The registered scorer reads cutoffs as {arm: {gate: {"cutoff": value}}}.
        self.frozen = {arm: {gate: {"cutoff": value} for gate, value in cutoffs[arm].items()} for arm in arms}
        self.setting = setting

    def score(self, setting, initials, small, fallback):
        if setting != self.setting:
            raise ValueError("Evaluation must use the fault setting frozen in development.")
        return self.score_frozen(setting, initials, small, fallback, self.frozen)

    def score_frozen(self, setting, initials, small, fallback, cutoffs):
        if setting != self.setting or cutoffs != self.frozen:
            raise ValueError("Frozen setting or cutoffs changed during evaluation.")
        rows, cutoffs = super().score_frozen(setting, initials, small, fallback, cutoffs)
        # Authorization is one shared dispatch, reported separately for each prompt arm.
        rows = [dict(row, arm=arm) for row in rows
                for arm in (self.arms if row["fault"] == TERMINAL else (row["arm"],))]
        return rows, cutoffs


WALL_CLOCK_FIELDS = {"seconds", "path_seconds", "mean_measured_component_path_seconds"}


def without_wall_clock(value):
    """Drop run-time wall-clock timings (ToolMisuseBench sandbox executions) before a replay comparison."""
    if isinstance(value, dict):
        return {key: without_wall_clock(item) for key, item in value.items() if key not in WALL_CLOCK_FIELDS}
    if isinstance(value, list):
        return [without_wall_clock(item) for item in value]
    return value


def first_difference(left, right, path="$"):
    """Name the first JSON path where two values differ, for a readable replay failure."""
    if type(left) is not type(right):
        return path
    if isinstance(left, dict):
        for key in sorted(set(left) | set(right)):
            if key not in left or key not in right:
                return f"{path}.{key}"
            found = first_difference(left[key], right[key], f"{path}.{key}")
            if found:
                return found
        return None
    if isinstance(left, list):
        if len(left) != len(right):
            return f"{path} (length {len(left)} vs {len(right)})"
        for index, (a, b) in enumerate(zip(left, right)):
            found = first_difference(a, b, f"{path}[{index}]")
            if found:
                return found
        return None
    return None if canonical(left) == canonical(right) else path


def bfcl_prompt_arms(plan):
    return tuple(smoke.REGISTERED_ARMS[arm][2] for arm in plan["arms"]
                 if smoke.REGISTERED_ARMS[arm][1] == "bfcl")


def collect_phases(evaluation, serve, toolmisuse, toolmisuse_cutoff):
    """small → fallback → small continuation; one server at a time."""
    setting = evaluation.setting if evaluation is not None else None
    initials = small = fallback = None
    tmb_records = tmb_fallbacks = None
    with serve("small", f"{setting or 'toolmisusebench'}-small") as request:
        if evaluation is not None:
            initials = evaluation.initials(request)
            small = evaluation.candidates(setting, initials, "small", request)
        if toolmisuse is not None:
            study, tasks, ledger, roles = toolmisuse
            tmb_records = collect_small_evaluation(study, tasks, ledger, roles["small"], request, toolmisuse_cutoff)
    with serve("fallback", f"{setting or 'toolmisusebench'}-fallback") as request:
        if evaluation is not None:
            fallback = evaluation.candidates(setting, initials, "fallback", request)
        if toolmisuse is not None:
            study, tasks, ledger, roles = toolmisuse
            tmb_fallbacks = collect_fallback_evaluation(study, tasks, tmb_records, ledger, roles["fallback"], request)
    rows = None
    if evaluation is not None:
        rows, _ = evaluation.score(setting, initials, small, fallback)
        with serve("small", f"{setting}-continuation") as request:
            evaluation.secondary(setting, initials, rows, request)
        matched_random(rows)
    return rows, tmb_records, tmb_fallbacks


def bfcl_summary(rows, cutoffs, panel, cases, arms):
    summary = run.summarize(rows, cutoffs, panel["design"]["bootstrap"])
    summary.pop("saturation")  # Evaluation cannot select a setting.
    summary["authorization_control"]["shared_dispatches"] = len(cases)
    summary["authorization_control"]["by_arm"] = {
        arm: {"planned": sum(r["fault"] == TERMINAL and r["arm"] == arm for r in rows),
              "exposed": sum(r["fault"] == TERMINAL and r["arm"] == arm and r["exposed"] for r in rows)}
        for arm in arms
    }
    return summary


def collect_evaluation(plan, inputs, output, *, image, revision, commit, verify_weights, started,
                       freeze_commit, replay=False, seed_source=None):
    """Collect (or, with replay=True, re-score from saved calls on CPU) one pair's held-out runs.

    With seed_source (Amendment 7), requests whose model and messages match a saved run are
    copied from it after checksum verification instead of being sent again.
    """
    generation = run.read(GENERATION)["single_sample"] | {"temperature": smoke.SAMPLING["temperature"]}
    if generation["server"]["max_model_len"] != 8192:
        raise ValueError("The evaluation context length differs from the registered smoke.")
    split = run.read(PANEL)["split"]
    bfcl_ids = (set(split["frozen_evaluation_case_ids"]), set(split["frozen_development_case_ids"]))
    prompt_arms = bfcl_prompt_arms(plan)
    wheel = inputs / WHEEL_NAME
    panel = cases = None
    if prompt_arms:
        panel, cases = load_panel(PANEL, wheel, run.PANEL_SHA, "evaluation")
        validate_case_ids([case.case_id for case in cases], *bfcl_ids, stage="evaluation")
    partitions = {"bfcl": bfcl_ids}
    has_toolmisuse = TOOLMISUSE_ARM in plan["arms"]
    if has_toolmisuse:
        development, evaluation_ids = toolmisuse_ids()
        partitions["toolmisusebench"] = (evaluation_ids, development)
    binding = {
        "split": "evaluation", "plan": {k: plan[k] for k in (
            "pair", "arms", "preflight_sha256", "models", "profiles", "registered_requests",
            "projected_seconds", "eval_planned_requests", "eval_server_starts", "eval_projected_seconds")},
        "cutoffs": plan["cutoffs"], "cutoff_sha256s": plan["cutoff_sha256s"],
        "bfcl_setting": plan["bfcl_setting"], "dev_run_manifest_sha256": plan["dev_run_manifest_sha256"],
        "freeze_tag": plan["freeze_tag"], "freeze_commit": freeze_commit,
        "case_ids": [case.case_id for case in cases] if cases else [],
        "panel_sha256": run.PANEL_SHA,
        "bfcl_wheel_sha256": digest(wheel.read_bytes()) if prompt_arms else None,
        "project_revision": revision, "image": image, "sampling": smoke.SAMPLING,
        "toolmisusebench": {
            "notebook_sha256": NOTEBOOK_SHA256, "evaluator_revision": EVALUATOR_REVISION,
            "evaluation_ids": sorted(partitions["toolmisusebench"][0]),
        } if has_toolmisuse else None,
    }
    if seed_source is not None:
        binding["seed_source_manifest_sha256"] = plan["seed_source_manifest_sha256"]
        binding["fallback_smoke_sha256"] = plan["fallback_smoke_sha256"]
    resumed_from_revision = None
    if replay:
        if not (output / "manifest.json").is_file():
            raise ValueError("Replay requires a saved evaluation checkpoint.")
        saved = run.read(output / "manifest.json")
        binding = binding | {"project_revision": saved["project_revision"], "image": saved["image"]}
    else:
        manifest_path = output / "manifest.json"
        if manifest_path.is_file():
            verified_digest(manifest_path)
            saved = run.read(manifest_path)
            # A runner fix may change only the code revision. Every saved request is still
            # bound to its exact messages and model profile, so keep the original binding.
            if saved != binding and {k: v for k, v in saved.items() if k != "project_revision"} == {
                    k: v for k, v in binding.items() if k != "project_revision"}:
                resumed_from_revision = saved["project_revision"]
                binding = saved
        archive_empty_incompatible_attempt(output, binding)
    limit = sum(plan["eval_projected_seconds"].values())
    budget = DevBudget(output / "gpu-budget.json", limit, commit if not replay else (lambda: None),
                       started=started)
    if replay:
        budget.check = lambda: None
        budget.checkpoint = lambda **_: None
    if seed_source is not None:
        from .pair_c import SeededEvalLedger
        ledger = SeededEvalLedger(output, budget, binding, partitions, seed_source)
    else:
        ledger = EvalLedger(output, budget, binding, partitions)
    binding_sha = verified_digest(output / "manifest.json")
    summary_path = output / "run-summary.json"
    if not replay and summary_path.exists():
        verified_digest(summary_path)
        existing = run.read(summary_path)
        if existing["status"] == "complete":
            return existing

    def serve(role, stage):
        if replay:
            @contextmanager
            def saved_only():
                def infer(messages):
                    raise ValueError("CPU replay found a request with no saved response.")
                yield infer
            return saved_only()
        return serving(plan, role, stage, generation, output, budget, verify_weights)

    software, failures, outputs = {}, [], {}
    status = "failed"
    started_collection = monotonic()
    try:
        budget.check()
        if not replay:
            hardware = smoke.check_runtime(plan["models"]["small"], smoke.MODAL_GPU)
            software = smoke.runtime_versions() | {"hardware": hardware}
            software["git"] = check_output(["git", "--version"], text=True).strip()
        if prompt_arms:
            run.preflight(cases, "evaluation")
        with ExitStack() as stack:
            evaluation = None
            if prompt_arms:
                evaluation = FrozenEvaluation(
                    panel, cases, ledger, generation, arms=prompt_arms, setting=plan["bfcl_setting"],
                    cutoffs={smoke.REGISTERED_ARMS[arm][2]: plan["cutoffs"][arm] for arm in plan["arms"]
                             if smoke.REGISTERED_ARMS[arm][1] == "bfcl"},
                )
                evaluation.profiles = plan["profiles"]
            toolmisuse = None
            if has_toolmisuse:
                study, tasks = stack.enter_context(frozen_tasks(inputs, "evaluation"))
                validate_case_ids([task.task_id for task in tasks], *partitions["toolmisusebench"],
                                  stage="evaluation")
                toolmisuse = (study, tasks, ledger, plan["profiles"])
            rows, records, fallbacks = collect_phases(
                evaluation, serve, toolmisuse, plan["cutoffs"].get(TOOLMISUSE_ARM, {}).get("gate"),
            )
            if rows is not None:
                outputs["bfcl-rows.json"] = rows
                outputs["bfcl-summary.json"] = bfcl_summary(
                    rows, evaluation.frozen, panel, cases, prompt_arms)
            if toolmisuse is not None:
                outputs["toolmisusebench-records.json"] = {"small": records, "fallback": fallbacks}
                outputs["toolmisusebench-summary.json"] = toolmisuse[0].analysis(records, fallbacks)
        for name, value in outputs.items():
            path = output / name
            if replay:
                verified_digest(path)
                saved_value = run.read(path)
                if name.startswith("toolmisusebench-"):
                    # The frozen study times each sandbox execution with the wall clock at run
                    # time. Those timings cannot be replayed; every other field must match.
                    saved_value, value = without_wall_clock(saved_value), without_wall_clock(value)
                if canonical(saved_value) != canonical(value):
                    raise ValueError(f"CPU replay diverged: {name} at {first_difference(saved_value, value)}")
            else:
                run.write_evidence(path, value)
        status = "complete"
    except CollectionStopped as stop:
        status = str(stop)
    except Exception as error:
        failures.append({"type": type(error).__name__, "message": str(error)})
        raise
    finally:
        if not replay:
            record = {
                "pair": plan["pair"], "split": "evaluation", "status": status,
                "run_manifest_sha256": binding_sha,
                "request_counts_this_invocation": dict(ledger.counts),
                "saved_requests": sum(1 for _ in (output / "calls").rglob("*.json")),
                "saved_transport_failures": sum(1 for _ in (output / "infrastructure_failures").rglob("*.json")),
                "gpu_seconds_cumulative": budget.seconds, "budget_limit_seconds": budget.limit,
                "eval_planned_requests": plan["eval_planned_requests"],
                "eval_projected_seconds": plan["eval_projected_seconds"],
                "collection_seconds_this_invocation": monotonic() - started_collection,
                "software": software, "image": image, "project_revision": revision,
                "first_project_revision": resumed_from_revision or binding["project_revision"],
                "freeze_tag": plan["freeze_tag"], "freeze_commit": freeze_commit,
                "failures": failures,
                "output_sha256s": {name: verified_digest(output / name) for name in outputs
                                   if (output / name).is_file()},
            }
            run.write_evidence(summary_path, record)
            budget.checkpoint(force=True, status=status)
    if replay:
        return {"pair": plan["pair"], "status": "replay_matches", "outputs": sorted(outputs)}
    return record
