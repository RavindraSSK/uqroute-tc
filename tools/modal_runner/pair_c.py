"""Amendment 7: Pair A's small model with a stronger fallback (Qwen2.5-72B-Instruct-AWQ).

Registered in docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_7_STRONGER_FALLBACK.md (tag
prereg-amendment-7). The small model, prompts, cases, faults, frozen fault setting, sampling,
Modal hardware and the frozen Pair A cutoffs are unchanged. Every request whose model and
messages match a saved Pair A held-out request (initial calls, small retries, small
continuations) is copied from that run after its checksum is verified, so only requests that
differ, mainly the fallback's, are sent.
"""

import shutil

from tools.bfcl_recovery_v1 import amendment2_manifest as manifest
from tools.bfcl_recovery_v1 import amendment2_smoke as smoke
from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.messages import request_messages
from tools.bfcl_recovery_v1.simulator import canonical, digest

from .dev_plan import load_pair, verified_digest
from .dev_records import EvalLedger
from .eval_plan import EVIDENCE as AMENDMENT6
from .eval_plan import evaluation_request_count, frozen_cutoffs

PAIR = "C"
FALLBACK = "qwen72b"
PREREG_TAG = "prereg-amendment-7"
REGISTRATION = "docs/research_track_v1/BFCL_RECOVERY_AMENDMENT_7_STRONGER_FALLBACK.md"
CONFIG = run.ROOT / "config/amendment7_stronger_fallback_v1.json"
EVIDENCE = run.ROOT / "docs/evidence/amendment7"
SMOKE = EVIDENCE / "smoke" / f"{FALLBACK}-smoke.json"
ALLOCATION = EVIDENCE / "allocation.json"
SOURCE_MANIFEST = AMENDMENT6 / "eval/A/manifest.json"
FROZEN_PATHS = [
    REGISTRATION,
    "config/amendment7_stronger_fallback_v1.json",
    "docs/evidence/amendment6/cutoff",
    "docs/evidence/amendment6/dev/A",
    "docs/evidence/amendment6/eval/A",
]


def request_binding(key, profile, messages):
    """The binding run.Ledger stores with every request (same fields, same order)."""
    original = digest(canonical(messages).encode())
    binding = {"key": key, "model": profile["model_id"], "messages_sha256": original}
    if profile.get("merge_consecutive_roles"):
        binding["prompt_sha256"] = original
        binding["merged_prompt_sha256"] = digest(
            canonical(request_messages(profile, messages)).encode()
        )
    return binding


class SeededEvalLedger(EvalLedger):
    """Held-out ledger that copies a request from a saved run when model and messages match."""

    def __init__(self, output, budget, binding, partitions, source):
        super().__init__(output, budget, binding, partitions)
        self.source = source

    def request(self, key, profile, messages, infer=None):
        profile_dict = {"model_id": profile} if isinstance(profile, str) else profile
        target = self.output / "calls" / (key + ".json")
        origin = self.source / "calls" / (key + ".json")
        if not target.exists() and origin.is_file():
            row = run.read(origin)
            if row["binding"] == request_binding(key, profile_dict, messages) and canonical(
                row["messages"]
            ) == canonical(messages):
                verified_digest(origin)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(origin, target)
                shutil.copyfile(
                    origin.with_suffix(".json.sha256"), target.with_suffix(".json.sha256")
                )
                self.counts["seeded"] += 1
        return super().request(key, profile, messages, infer)


def load_c_plan(smoke_report=SMOKE, evidence=AMENDMENT6):
    """Pair A's frozen plan with the Amendment 7 fallback, checked before any GPU is allocated."""
    config = run.read(CONFIG)
    profile = smoke.profile_for(FALLBACK, smoke.MODAL_GPU)
    if config["fallback"]["profile"] != profile or config["small_pair"] != "A":
        raise ValueError(
            "The Amendment 7 configuration differs from the registered fallback profile."
        )
    plan = load_pair("A")
    frozen = frozen_cutoffs("A", plan, evidence)
    verified_digest(smoke_report)
    report = manifest.load_reports([smoke_report])[FALLBACK, smoke.MODAL_GPU]
    if (
        report["status"] != "pass"
        or report["binding"]["catalog_sha256"] != smoke.DEVELOPMENT_CATALOG_SHA256
    ):
        raise ValueError(
            "The Amendment 7 fallback did not pass its smoke on the registered catalog."
        )
    split = run.read(run.ROOT / "config/bfcl_multiturn_panel_v1.json")["split"]
    small_report = run.read(
        run.ROOT / "docs/evidence/amendment4/smoke" / f"{plan['models']['small']}-smoke.json"
    )
    reports = {"small": small_report, "fallback": report}
    starts = {"small": 2, "fallback": 1}  # small → fallback → small continuation
    counts, seconds, registered, projected = {}, {}, {}, {}
    for role, entry in reports.items():
        request_plan = entry["binding"]["request_plan"]
        counts[role] = evaluation_request_count(request_plan, plan["arms"], role, split)
        seconds[role] = smoke.projected_seconds_for(
            entry["probes"],
            counts[role],
            entry["startup_seconds"] * starts[role],
            smoke.MODAL_GPU,
            rule="v6",
        )
        registered[role] = smoke.count_requests(request_plan, plan["arms"])
        projected[role] = smoke.projected_seconds_for(
            entry["probes"], registered[role], entry["startup_seconds"], smoke.MODAL_GPU, rule="v6"
        )
    return {
        "pair": PAIR,
        "arms": plan["arms"],
        "preflight_sha256": plan["preflight_sha256"],
        "models": {"small": plan["models"]["small"], "fallback": FALLBACK},
        "profiles": {"small": plan["profiles"]["small"], "fallback": profile},
        "registered_requests": registered,
        "projected_seconds": projected,
        "eval_planned_requests": counts,
        "eval_server_starts": starts,
        "eval_projected_seconds": seconds,
        "fallback_smoke_sha256": digest(smoke_report.read_bytes()),
        "seed_source_manifest_sha256": verified_digest(SOURCE_MANIFEST),
        "freeze_tag": PREREG_TAG,
    } | frozen


def check_allocation(plan, path=ALLOCATION):
    """Run only if the recorded remaining Modal budget covers the projected held-out collection."""
    if not path.is_file():
        raise ValueError(
            "Record the remaining Modal budget in docs/evidence/amendment7/allocation.json first."
        )
    verified_digest(path)
    allocation = run.read(path)
    remaining = allocation.get("modal_remaining_quota_seconds")
    if type(remaining) is not int or not str(allocation.get("availability_evidence", "")).strip():
        raise ValueError("The Amendment 7 allocation needs integer remaining seconds and evidence.")
    if remaining < sum(plan["eval_projected_seconds"].values()):
        raise ValueError(
            "The remaining budget does not cover the projected collection; Amendment 7 stops."
        )
    return allocation


def check_seed_source(source):
    """The saved Pair A run on the volume must be the committed held-out run."""
    manifest_path = source / "manifest.json"
    if digest(manifest_path.read_bytes()) != verified_digest(SOURCE_MANIFEST):
        raise ValueError("The seed run differs from the committed Pair A held-out run.")
    return verified_digest(manifest_path)
