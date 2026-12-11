"""Bind held-out evaluation to the frozen development cutoffs before allocating a GPU."""

from tools.bfcl_recovery_v1 import amendment2_manifest as manifest
from tools.bfcl_recovery_v1 import amendment2_smoke as smoke
from tools.bfcl_recovery_v1.run import ROOT, read

from .dev_plan import load_pair, verified_digest

EVIDENCE = ROOT / "docs/evidence/amendment6"
CUTOFFS = EVIDENCE / "cutoff"
TOOLMISUSE_EVALUATION_TASKS = 120  # Registered panel size (panels.json "evaluation").


def freeze_tag(pair):
    return f"freeze-cutoff-pair-{pair.lower()}"


def frozen_cutoffs(pair, plan, evidence=EVIDENCE):
    """Verify every retained arm's frozen cutoff against the committed development evidence."""
    dev = evidence / "dev" / pair
    run_manifest_sha = verified_digest(dev / "manifest.json")
    run_manifest = read(dev / "manifest.json")
    if run_manifest["split"] != "development" or run_manifest["plan"] != plan:
        raise ValueError(f"Committed Pair {pair} development evidence differs from the frozen plan.")
    summary_path = dev / "run-summary.json"
    verified_digest(summary_path)
    summary = read(summary_path)
    if summary["status"] != "complete" or summary["run_manifest_sha256"] != run_manifest_sha:
        raise ValueError(f"Pair {pair} development is not complete.")
    cutoffs, settings, records = {}, set(), {}
    for arm in plan["arms"]:
        path = evidence / "cutoff" / f"{arm}.json"
        if not path.is_file():
            raise ValueError(f"No frozen development cutoff for {arm}; it cannot be evaluated.")
        cutoff_sha = verified_digest(path)
        record = read(path)
        arm_sha = verified_digest(dev / "arms" / f"{arm}.json")
        if (record["arm"] != arm or record["split"] != "development"
                or record["run_manifest_sha256"] != run_manifest_sha
                or record["source_arm_sha256"] != arm_sha
                or summary["arm_record_sha256s"][arm] != arm_sha):
            raise ValueError(f"The frozen cutoff for {arm} does not match the committed development run.")
        values = record["cutoffs"]
        if values["gate"]["status"] != "frozen" or any(
            value["eligible"] and value["status"] != "frozen" for value in values.values()
        ):
            raise ValueError(f"The development cutoff for {arm} is not frozen.")
        cutoffs[arm] = {gate: value["cutoff"] for gate, value in values.items()}
        records[arm] = cutoff_sha
        if manifest.REGISTERED_ARMS[arm][1] == "bfcl":
            settings.add(record["fault_setting"])
    if len(settings) > 1:
        raise ValueError("BFCL arms of one pair froze different fault settings.")
    return {
        "cutoffs": cutoffs, "cutoff_sha256s": records, "bfcl_setting": next(iter(settings), None),
        "dev_run_manifest_sha256": run_manifest_sha,
    }


def evaluation_request_count(request_plan, retained_arms, role, split):
    """Scale the registered per-case-setting BFCL allowance to the held-out panel (one frozen setting)."""
    dev_case_settings = len(split["frozen_development_case_ids"]) * 2
    eval_cases = len(split["frozen_evaluation_case_ids"])
    total_case_settings = dev_case_settings + eval_cases
    count, has_bfcl = 0, False
    for arm in retained_arms:
        _, benchmark, _ = manifest.REGISTERED_ARMS[arm]
        if benchmark == "bfcl":
            has_bfcl = True
            per_case, remainder = divmod(request_plan["arm_requests"][arm], total_case_settings)
            if remainder:
                raise ValueError(f"Uneven registered request allowance for {arm}.")
            count += per_case * eval_cases
        else:
            # One initial and at most one retry for the small model; one fallback per task.
            count += (2 if role == "small" else 1) * TOOLMISUSE_EVALUATION_TASKS
    if has_bfcl and role == "small":
        count += eval_cases
    return count


def load_eval_pair(pair, evidence=EVIDENCE):
    plan = load_pair(pair)
    frozen = frozen_cutoffs(pair, plan, evidence)
    split = read(ROOT / "config/bfcl_multiturn_panel_v1.json")["split"]
    benchmarks = {manifest.REGISTERED_ARMS[arm][1] for arm in plan["arms"]}
    starts = {"small": 2 if "bfcl" in benchmarks else 1, "fallback": 1}
    counts, seconds = {}, {}
    for role in ("small", "fallback"):
        report = read(ROOT / "docs/evidence/amendment4/smoke" / f"{plan['models'][role]}-smoke.json")
        counts[role] = evaluation_request_count(report["binding"]["request_plan"], plan["arms"], role, split)
        seconds[role] = smoke.projected_seconds_for(
            report["probes"], counts[role], report["startup_seconds"] * starts[role], smoke.MODAL_GPU, rule="v6",
        )
    return plan | frozen | {
        "freeze_tag": freeze_tag(pair), "eval_planned_requests": counts,
        "eval_server_starts": starts, "eval_projected_seconds": seconds,
    }


def verify_freeze(pair, root=ROOT, git=None):
    """Run on the local machine before any GPU is allocated.

    The freeze tag must exist, be an ancestor of HEAD, and the committed cutoffs and
    development evidence must be unchanged since the tag, with no local edits.
    Returns the tag's commit.
    """
    return verify_tag(freeze_tag(pair), [
        "docs/evidence/amendment6/cutoff", f"docs/evidence/amendment6/dev/{pair}"], root, git,
        what=f"freeze the Pair {pair} cutoffs before evaluation")


def verify_tag(tag, paths, root=ROOT, git=None, what="create it first"):
    import subprocess

    def run_git(*args, check=True):
        if git is not None:
            return git(*args)
        result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
        if check and result.returncode != 0:
            raise ValueError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
        return result

    commit = run_git("rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}", check=False)
    if commit.returncode != 0 or not commit.stdout.strip():
        raise ValueError(f"Tag {tag} is missing: {what}.")
    if run_git("merge-base", "--is-ancestor", tag, "HEAD", check=False).returncode != 0:
        raise ValueError(f"Tag {tag} is not an ancestor of HEAD.")
    if run_git("diff", "--quiet", tag, "HEAD", "--", *paths, check=False).returncode != 0:
        raise ValueError(f"Frozen evidence changed after {tag}.")
    status = run_git("status", "--porcelain", "--untracked-files=all", "--", *paths).stdout.strip()
    if status:
        raise ValueError(f"Uncommitted changes in the frozen evidence: {status.splitlines()[0]}")
    return commit.stdout.strip()
