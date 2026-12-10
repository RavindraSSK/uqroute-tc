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
    frozen = notebook_inputs()
    rows = json.loads(frozen["panels.json"])["development"]
    allowed, held_out = toolmisuse_ids()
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
            if not (cache / study.SPLITS["pilot"][0]).is_file():
                raise FileNotFoundError("Stage the pinned ToolMisuseBench dev.jsonl before collection.")
            selected = [task for task in study.fetch_data(cache, "pilot") if task.task_id in allowed]
            if {task.task_id for task in selected} != allowed or len(selected) != len(allowed):
                raise ValueError("ToolMisuseBench development inputs differ from the frozen panel.")
            tasks = {task.task_id: task for task in selected}
            for row in rows:
                task = tasks[row["task_id"]]
                if (task.task_id in held_out
                        or study.messages_sha256(study.first_messages(task)) != row["prompt_sha256"]):
                    raise ValueError("Invalid frozen ToolMisuseBench development prompt.")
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
