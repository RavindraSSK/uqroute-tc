"""Development-only request bindings and evidence output."""

from collections import Counter

from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.amendment2_smoke import REGISTERED_ARMS

from .dev_plan import verified_digest


def validate_case_ids(case_ids, allowed, excluded, stage="development"):
    ids = set(case_ids)
    if ids & excluded:
        other = "held-out" if stage == "development" else "development"
        raise ValueError(f"A {other} case ID was supplied to {stage} collection.")
    if not ids <= allowed:
        raise ValueError(f"A case ID is outside the registered {stage} panel.")


def validate_request_key(key, partitions, stage="development"):
    parts = key.split("/")
    if any(part in {"", ".", ".."} or "\\" in part for part in parts):
        raise ValueError(f"Invalid {stage} request key.")
    if parts[0] == "toolmisusebench" and len(parts) == 3:
        benchmark, case_id = parts[0], parts[1]
    elif parts[0] == "initial" and len(parts) == 2:
        benchmark, case_id = "bfcl", parts[1]
    elif parts[0] in run.PHASES and len(parts) in {5, 6}:
        benchmark, case_id = "bfcl", parts[2]
    else:
        raise ValueError(f"Unknown {stage} request stage.")
    if benchmark not in partitions:
        raise ValueError(f"This benchmark is outside the retained {stage} plan.")
    validate_case_ids([case_id], *partitions[benchmark], stage=stage)


def archive_empty_incompatible_attempt(output, binding):
    """Preserve a prior pre-request attempt before changing its binding."""
    manifest = output / "manifest.json"
    if not manifest.is_file() or run.read(manifest) == binding:
        return
    for name in ("calls", "infrastructure_failures"):
        records = output / name
        if records.is_symlink() or (records.exists() and not records.is_dir()):
            return
        if any(entry.is_symlink() or not entry.is_dir() for entry in records.rglob("*")):
            return

    attempt = 1
    while True:
        archived = output.with_name(f"{output.name}.attempt{attempt}")
        if not archived.exists() and not archived.is_symlink():
            output.rename(archived)
            return
        attempt += 1


class DevLedger(run.Ledger):
    stage = "development"

    def __init__(self, output, budget, binding, partitions):
        super().__init__(output, lambda _: budget.checkpoint(), binding, include_evidence=True)
        self.partitions = partitions
        self.budget = budget
        self.counts = Counter()
        self.call_paths = {}

    def request(self, key, profile, messages, infer=None):
        validate_request_key(key, self.partitions, self.stage)
        self.budget.check()
        path = self.output / "calls" / (key + ".json")
        exists = path.exists()
        has_checksum = path.with_suffix(".json.sha256").is_file()
        if exists and has_checksum:
            verified_digest(path)
        result = super().request(key, profile, messages, infer)
        if exists and not has_checksum:
            # An interrupted sidecar write does not require another model request.
            run.write_checksum(path)
        self.counts["reused" if exists else "new"] += 1
        self.call_paths[key] = path
        return result

    def arm_records(self, arm, setting, cutoff_inputs, decision):
        _, benchmark, prompt_arm = REGISTERED_ARMS[arm]
        records = {}
        for key, path in sorted(self.call_paths.items()):
            parts = key.split("/")
            if benchmark == "toolmisusebench":
                relevant = parts[0] == benchmark
            else:
                relevant = parts[0] == "initial" or (
                    parts[0] in run.PHASES and (parts[1] == "continuation" or parts[4] == prompt_arm)
                )
            if relevant:
                records[path.relative_to(self.output).as_posix()] = verified_digest(path)
        return {
            "arm": arm, "split": self.stage, "fault_setting": setting, "decision": decision,
            "request_sha256s": records,
            "cutoff_inputs": {
                gate: [{"action": item["action"], "nll": item["nll"]} for item in values if item is not None]
                for gate, values in cutoff_inputs.items()
            },
        }


class EvalLedger(DevLedger):
    """Held-out requests only: every key must name a frozen evaluation case."""

    stage = "evaluation"
