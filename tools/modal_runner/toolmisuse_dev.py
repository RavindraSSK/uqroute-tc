"""Adapt the pinned ToolMisuseBench original-prompt development study to a BFCL Ledger."""

import ast
from contextlib import contextmanager
from importlib.util import module_from_spec, spec_from_file_location
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from pathlib import Path

from tools.bfcl_recovery_v1.run import ROOT
from tools.bfcl_recovery_v1.simulator import digest

NOTEBOOK = ROOT / "notebooks/UQRoute_TC_Main_Experiments_Kaggle.ipynb"
NOTEBOOK_SHA256 = "6b1f03300d75226e72c8a5e0431d715d813565333bd139dcff5d557aae2eefd2"
EVALUATOR_REVISION = "b6ee3412f98d2058ee487e182a72b26c58046d51"


def notebook_inputs():
    raw = NOTEBOOK.read_bytes().replace(b"\r\n", b"\n")
    if digest(raw) != NOTEBOOK_SHA256:
        raise ValueError("ToolMisuseBench notebook differs from the frozen study.")
    cells = json.loads(raw)["cells"]
    cell = next(c for c in cells if c["id"] == "frozen-inputs")
    assignment = next(node for node in ast.parse("".join(cell["source"])).body
                      if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "SOURCES")
    return ast.literal_eval(assignment.value)


def toolmisuse_ids():
    panels = json.loads(notebook_inputs()["panels.json"])
    dev = {row["task_id"] for row in panels["development"]}
    held_out = {row["task_id"] for row in panels["evaluation"]}
    if not dev or dev & held_out:
        raise ValueError("ToolMisuseBench development and held-out case IDs overlap.")
    return dev, held_out


@contextmanager
def development_tasks(inputs):
    with frozen_tasks(inputs, "development") as loaded:
        yield loaded


@contextmanager
def frozen_tasks(inputs, stage):
    """Load one frozen ToolMisuseBench panel (development or evaluation) with the pinned evaluator."""
    if stage not in {"development", "evaluation"}:
        raise ValueError("Unknown ToolMisuseBench panel.")
    frozen = notebook_inputs()
    rows = json.loads(frozen["panels.json"])[stage]
    development, evaluation = toolmisuse_ids()
    allowed, excluded = (development, evaluation) if stage == "development" else (evaluation, development)
    split = "pilot" if stage == "development" else "test"
    bundle = inputs / "toolmisusebench.bundle"
    if not bundle.is_file():
        raise FileNotFoundError("Stage the pinned ToolMisuseBench evaluator bundle before collection.")
    with TemporaryDirectory() as tmp:
        evaluator = Path(tmp) / "evaluator"
        subprocess.run(["git", "clone", "--quiet", "--no-checkout", str(bundle), str(evaluator)], check=True)
        checkout = ["git", "-C", str(evaluator)]
        subprocess.run([*checkout, "checkout", "--quiet", "--detach", EVALUATOR_REVISION], check=True)
        module_path = Path(tmp) / "study.py"
        module_path.write_text(frozen["study.py"], encoding="utf-8", newline="\n")
        spec = spec_from_file_location("_uqroute_frozen_toolmisuse_study", module_path)
        study = module_from_spec(spec)
        sys.path.insert(0, str(evaluator))
        try:
            spec.loader.exec_module(study)
            cache = inputs / "toolmisusebench-data"
            filename = study.SPLITS[split][0]
            if not (cache / filename).is_file():
                raise FileNotFoundError(f"Stage the pinned ToolMisuseBench {filename} before collection.")
            selected = [task for task in study.fetch_data(cache, split) if task.task_id in allowed]
            if {task.task_id for task in selected} != allowed or len(selected) != len(allowed):
                raise ValueError(f"ToolMisuseBench {stage} inputs differ from the frozen panel.")
            tasks = {task.task_id: task for task in selected}
            for row in rows:
                task = tasks[row["task_id"]]
                if (task.task_id in excluded
                        or study.messages_sha256(study.first_messages(task)) != row["prompt_sha256"]):
                    raise ValueError(f"Invalid frozen ToolMisuseBench {stage} prompt.")
            yield study, [tasks[row["task_id"]] for row in rows]
        finally:
            sys.path.pop(0)


def collect_original(study, tasks, ledger, profile, infer):
    """Collect the initial and original retry passes used for development cutoff fitting."""
    candidates = []
    for task in tasks:
        key = f"toolmisusebench/{task.task_id}"
        messages = study.first_messages(task)
        initial = ledger.request(f"{key}/initial", profile, messages, infer)
        outcome = study.execute(task, initial["action"])
        retry = study.retry_context(messages, initial, outcome["first_result"])
        if retry is not None:
            candidates.append(ledger.request(f"{key}/retry", profile, retry, infer))
    return candidates


def _keyed_call(ledger, profile, infer, task_id, stages):
    """Name the frozen study's successive model calls for one task with fixed Ledger keys."""
    names = iter(stages)

    def call(messages):
        try:
            stage = next(names)
        except StopIteration:
            raise ValueError(f"Unexpected extra model call for ToolMisuseBench task {task_id}.") from None
        return ledger.request(f"toolmisusebench/{task_id}/{stage}", profile, messages, infer)

    return call


def collect_small_evaluation(study, tasks, ledger, profile, infer, cutoff):
    """Run the frozen study's small-model record (initial, retry, frozen gate) on held-out tasks."""
    if type(cutoff) not in (int, float):
        raise ValueError("A frozen numeric ToolMisuseBench cutoff is required for evaluation.")
    return [study.small_record(task, _keyed_call(ledger, profile, infer, task.task_id, ("initial", "retry")),
                               cutoff)
            for task in tasks]


def collect_fallback_evaluation(study, tasks, records, ledger, profile, infer):
    """Run the frozen study's fallback record for every held-out task with a recovery context."""
    if [task.task_id for task in tasks] != [record["task_id"] for record in records]:
        raise ValueError("ToolMisuseBench fallback tasks differ from the small-model records.")
    return [study.fallback_record(task, record, _keyed_call(ledger, profile, infer, task.task_id, ("fallback",)))
            for task, record in zip(tasks, records, strict=True)]
