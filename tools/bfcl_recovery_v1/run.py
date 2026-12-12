"""Collect, replay and archive the frozen BFCL development panel only."""

import argparse
from collections import Counter
from contextlib import ExitStack, contextmanager
import json
from pathlib import Path
import subprocess
from urllib.error import URLError
from zipfile import ZIP_DEFLATED, ZipFile

from uqroute_tc.inference.pilot import _atomic_json, token_evidence

from .client import model_server, recovery_request, tool_action
from .experiment import (
    ARMS, POLICIES, continue_conversation, development_intervals, first_messages, fit_cutoff, matched_random,
    persistent_reachability, recovery_results, replay_recovery, request_history, routing_candidate, saturation,
)
from .messages import request_messages
from .simulator import PHASES, RECOVERABLE, TERMINAL, Simulator, canonical, digest, load_dev, matches_turn, reference_turn


ROOT = Path(__file__).resolve().parents[2]
PANEL_SHA = "2c365fbe46ce4eca84b310e3e6be2063de0113b0aa06a433594fb31cf7863b21"
ARCHIVE = "uqroute_bfcl_development.zip"
BATCH = 10
PORT = 8791


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_checksum(path):
    sidecar = path.with_suffix(path.suffix + ".sha256")
    temporary = sidecar.with_suffix(".tmp")
    temporary.write_text(f"{digest(path.read_bytes())}  {path.name}\n", encoding="utf-8", newline="\n")
    temporary.replace(sidecar)


def write_evidence(path, value):
    _atomic_json(path, value)
    write_checksum(path)


def archive(output, destination, name=ARCHIVE):
    destination.mkdir(parents=True, exist_ok=True)
    path = destination / name
    tmp = path.with_suffix(".tmp")
    with ZipFile(tmp, "w", compression=ZIP_DEFLATED) as stream:
        for file in sorted(output.rglob("*")):
            if file.is_file() and not file.name.endswith(".tmp"):
                stream.write(file, file.relative_to(output))
    tmp.replace(path)
    sidecar = path.with_suffix(".zip.sha256")
    temp_hash = sidecar.with_suffix(".tmp")
    temp_hash.write_text(f"{digest(path.read_bytes())}  {path.name}\n", encoding="utf-8", newline="\n")
    temp_hash.replace(sidecar)
    return path


class Ledger:
    def __init__(self, output, checkpoint, binding, *, include_evidence=False):
        self.output = output
        self.checkpoint = checkpoint
        self.completed = 0
        self.include_evidence = include_evidence
        path = output / "manifest.json"
        if path.exists():
            if read(path) != binding:
                raise ValueError("Checkpoint is bound to a different code revision or panel.")
        else:
            if output.exists() and any(output.iterdir()):
                raise ValueError("Checkpoint has no binding manifest.")
            self.write(path, binding)

    def write(self, path, value):
        (_atomic_json if not self.include_evidence else write_evidence)(path, value)

    def request(self, key, profile, messages, infer=None):
        path = self.output / "calls" / (key + ".json")
        profile = {"model_id": profile} if isinstance(profile, str) else profile
        original_hash = digest(canonical(messages).encode())
        binding = {"key": key, "model": profile["model_id"], "messages_sha256": original_hash}
        if profile.get("merge_consecutive_roles"):
            binding["prompt_sha256"] = original_hash
            binding["merged_prompt_sha256"] = digest(canonical(request_messages(profile, messages)).encode())
        if path.exists():
            row = read(path)
            if row["binding"] != binding or canonical(row["messages"]) != canonical(messages):
                raise ValueError(f"Checkpoint inputs differ: {key}")
            response = row["response"]
            parsed = tool_action(response["choice"])
            evidence = token_evidence(response["choice"])
            if self.include_evidence and row.get("token_evidence") != evidence:
                raise ValueError(f"Checkpoint token evidence does not reproduce: {key}")
            if response["action"] != (parsed.model_dump() if parsed else None) or response["nll"] != (
                    evidence.get("mean_token_nll") if evidence["valid"] else None):
                raise ValueError(f"Checkpoint model response does not reproduce: {key}")
            return response
        if infer is None:
            raise FileNotFoundError(f"Missing saved response: {key}")
        try:
            response = infer(messages)
        except (URLError, TimeoutError, OSError, ValueError) as error:
            failure = self.output / "infrastructure_failures" / (key + ".json")
            self.write(failure, {"binding": binding, "error_type": type(error).__name__, "error": str(error)})
            raise
        row = {"binding": binding, "messages": messages, "response": response}
        if self.include_evidence:
            row["token_evidence"] = token_evidence(response["choice"])
        self.write(path, row)
        self.completed += 1
        if self.completed % BATCH == 0:
            self.checkpoint(self.output)
            print(f"Saved {self.completed} new model responses in this invocation.", flush=True)
        return row["response"]


class Development:
    def __init__(self, panel, cases, ledger, generation, *, arms=ARMS, faults=RECOVERABLE,
                 terminal=True):
        self.faults = faults
        self.terminal = terminal
        self.panel = panel
        self.cases = cases
        self.ledger = ledger
        self.generation = generation
        self.arms = arms
        self.profiles = panel["models_and_requests"]["profiles"]
        self.fraction = panel["models_and_requests"]["per_arm_development_optional_referral_fraction"]
        self.seed = panel["design"]["bootstrap"]["seed"]

    def ask(self, key, role, messages, infer=None):
        return self.ledger.request(key, self.profiles[role], messages, infer)

    def initials(self, infer=None):
        return {case.case_id: self.ask(f"initial/{case.case_id}", "small", first_messages(case), infer)
                for case in self.cases}

    def candidates(self, setting, initials, role, infer=None):
        records = {}
        for case in self.cases:
            initial = initials[case.case_id]
            for fault in self.faults:
                for arm in self.arms:
                    for hybrid in (False, True):
                        history = request_history(case, initial, fault, setting, arm, hybrid, self.seed)
                        if history is None:
                            continue
                        policy = "hybrid" if hybrid else "standard"
                        key = (case.case_id, fault, arm, policy)
                        records[key] = self.ask(f"{setting}/{role}/" + "/".join(key), role, history, infer)
        return records

    def cutoff_inputs(self, small):
        cases = {case.case_id: case for case in self.cases}
        return {
            arm: {gate: [
                routing_candidate(cases[case_id], candidate)
                for (case_id, _, which, kind), candidate in small.items()
                if (which, kind) == (arm, policy)
            ] for gate, policy in (("gate", "standard"), ("hybrid", "hybrid"))}
            for arm in self.arms
        }

    def score(self, setting, initials, small, fallback):
        cutoffs = {
            arm: {gate: fit_cutoff(candidates, self.fraction) for gate, candidates in gates.items()}
            for arm, gates in self.cutoff_inputs(small).items()
        }
        return self.score_frozen(setting, initials, small, fallback, cutoffs)

    def score_frozen(self, setting, initials, small, fallback, cutoffs):
        rows = []
        for case in self.cases:
            case_id = case.case_id
            for fault in self.faults:
                for arm in self.arms:
                    key = (case_id, fault, arm)
                    pair = {
                        "small": small.get((*key, "standard")), "fallback": fallback.get((*key, "standard")),
                        "hybrid_small": small.get((*key, "hybrid")), "hybrid_fallback": fallback.get((*key, "hybrid")),
                    }
                    row = recovery_results(case, initials[case_id], fault, setting, arm, pair,
                                           {gate: value["cutoff"] for gate, value in cutoffs[arm].items()}, self.seed)
                    if row["exposed"] and setting == "persistent" and arm == ARMS[0]:
                        # Look across both prompt arms for an actual single-attempt executable witness.
                        proposed = [source[(*key[:2], other_arm, "standard")]["action"]
                                    for source in (small, fallback) for other_arm in self.arms]
                        row["one_attempt_reachability"] = persistent_reachability(
                            case, initials[case_id], fault, self.seed, proposed)
                    rows.append(row)
            if self.terminal:
                rows.append(recovery_results(case, initials[case_id], TERMINAL, setting,
                                             "terminal", {}, {}, self.seed))
        return rows, cutoffs

    def secondary(self, setting, initials, rows, infer=None):
        cases = {case.case_id: case for case in self.cases}
        completed = {}
        for row in rows:
            if "policies" not in row:
                continue
            policies = row["policies"]
            case = cases[row["case_id"]]
            for name, result in policies.items():
                if name == "oracle":
                    continue
                result["full_conversation"] = False
                if not result["success"]:
                    continue
                action = result["actions"][-1]
                sim, observation = replay_recovery(case, initials[case.case_id], row, result["actions"],
                                                   setting, self.seed)
                # Save/pair identical continuation inputs across policies.
                # Primary success already establishes the reference state, including the
                # simulator RNG stream. The continuation sees this action/result pair.
                history_key = digest(canonical([case.case_id, action, observation]).encode())
                if history_key not in completed:
                    def request(turn, step, messages):
                        key = f"{setting}/continuation/{case.case_id}/{history_key}/{turn}-{step}"
                        return self.ask(key, "small", messages, infer)

                    completed[history_key] = continue_conversation(case, sim, action, observation, request)
                result["full_conversation"] = completed[history_key]
            policies["oracle"]["full_conversation"] = any(policies[name]["full_conversation"]
                                                          for name in ("small", "fallback"))

    @contextmanager
    def model(self, role, stage):
        profile = self.profiles[role]
        with ExitStack() as stack:
            endpoint = None

            def request(messages):
                nonlocal endpoint
                if endpoint is None:
                    endpoint = stack.enter_context(model_server(
                        ROOT, self.ledger.output, stage, profile, self.generation,
                        2 if role == "small" else 1, PORT))
                return recovery_request(endpoint, profile, messages, self.generation)

            yield request


def summarize(rows, cutoffs, bootstrap, arms=ARMS):
    strata = {}
    for arm in arms:
        strata[arm] = {}
        for fault in RECOVERABLE:
            planned = [row for row in rows if (row["arm"], row["fault"]) == (arm, fault)]
            exposed = [row for row in planned if row["exposed"]]
            policies = {}
            for name in POLICIES:
                metrics = [row["policies"][name] for row in exposed]
                counts = {"primary_successes": sum(x["success"] for x in metrics),
                          "full_conversation_successes": sum(x["full_conversation"] for x in metrics)}
                if name != "oracle":
                    counts.update(tool_attempts=sum(x["tool_attempts"] for x in metrics),
                                  small_retry_calls=sum(x["model_calls"]["small_retry"] for x in metrics),
                                  fallback_calls=sum(x["model_calls"]["fallback"] for x in metrics))
                policies[name] = counts
            strata[arm][fault] = {"planned": len(planned), "exposed": len(exposed),
                                  "exposure": dict(Counter(row["exposure"] for row in planned)), "policies": policies}
    overall = {}
    for arm, faults in strata.items():
        overall[arm] = {}
        if all(values["exposed"] for values in faults.values()):
            for policy in POLICIES:
                overall[arm][policy] = {
                    name: sum(values["policies"][policy][name] / values["exposed"] for values in faults.values())
                    / len(faults) for name in ("primary_successes", "full_conversation_successes")
                }
    terminal = [row for row in rows if row["fault"] == TERMINAL]
    reachability = {}
    for fault in RECOVERABLE:
        counts = Counter(row["one_attempt_reachability"]["status"] for row in rows
                         if row["fault"] == fault and "one_attempt_reachability" in row)
        if counts:
            reachability[fault] = dict(counts)
    return {"cutoffs": cutoffs, "saturation": saturation(rows, arms), "by_arm_and_fault": strata,
            "persistent_reachability_witness_counts": reachability,
            "fault_macro_rates": overall,
            "authorization_control": {
                "planned": len(terminal), "exposed": sum(row["exposed"] for row in terminal),
                "terminated_without_retry_or_change": sum(t["recovery_calls"] == 0 and t["state_unchanged"]
                    for row in terminal if (t := row.get("terminal"))),
            },
            "paired_primary_intervals": development_intervals(rows, bootstrap, arms)}


def preflight(cases, split="development"):
    for case in cases:
        left, right = Simulator(case), Simulator(case)
        if len(case.turns) != len(case.references):
            raise ValueError(f"Reference trajectory length differs for {case.case_id}")
        for expressions in case.references:
            actual = reference_turn(left, expressions)
            expected = reference_turn(right, expressions)
            if expressions and not matches_turn(left, right, actual, expected):
                raise ValueError(f"Pinned reference execution mismatch for {case.case_id}")
    print(f"CPU preflight passed for all {len(cases)} frozen {split} reference trajectories.")


def check_runtime():
    from importlib.metadata import version

    gpu_list = subprocess.check_output(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], text=True)
    if sum("T4" in name.split() for name in gpu_list.splitlines()) != 2 or version("vllm") != "0.30.0":
        raise RuntimeError("The frozen serving profile requires Kaggle T4 ×2 and vLLM 0.30.0.")


def development_decision(setting, sats, cutoffs):
    if any(value["denominator"] == 0 for value in sats.values()):
        return "stop_no_exposure"
    if any(value["trigger"] for value in sats.values()):
        return "switch_to_persistent" if setting == "transient" else "stop_persistent_saturation"
    if any(value["gate"]["cutoff"] is None or
           (value["hybrid"]["eligible"] and value["hybrid"]["cutoff"] is None)
           for value in cutoffs.values()):
        return "stop_insufficient_scored_development"
    return "development_complete"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--archive-dir", type=Path)
    parser.add_argument("--mode", choices=("preflight", "collect", "replay"), default="preflight")
    args = parser.parse_args()
    panel, cases = load_dev(ROOT / "config/bfcl_multiturn_panel_v1.json", args.wheel, PANEL_SHA)
    preflight(cases)
    if args.mode == "preflight":
        return
    if args.out is None or args.archive_dir is None:
        parser.error("collect and replay require --out and --archive-dir")
    if args.archive_dir.resolve().is_relative_to(args.out.resolve()):
        parser.error("Keep the archive outside the checkpoint directory.")

    collect = args.mode == "collect"
    if not collect and not (args.out / "manifest.json").is_file():
        parser.error("replay requires a saved development checkpoint")
    if collect:
        check_runtime()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    binding = {"split": "development", "project_revision": revision, "panel_sha256": PANEL_SHA,
               "bfcl_wheel_sha256": digest(args.wheel.read_bytes()), "case_ids": [case.case_id for case in cases]}
    ledger = Ledger(args.out, lambda directory: archive(directory, args.archive_dir), binding)
    generation = read(ROOT / "docs/config/task1_single_sample_v1.json")["single_sample"]
    dev = Development(panel, cases, ledger, generation)
    settings = {}
    reached_decision = False
    try:
        for setting in PHASES:
            if collect:
                with dev.model("small", setting + "-small") as request:
                    initials = dev.initials(request)
                    small = dev.candidates(setting, initials, "small", request)
                with dev.model("fallback", setting + "-fallback") as request:
                    fallback = dev.candidates(setting, initials, "fallback", request)
            else:
                initials = dev.initials()
                small = dev.candidates(setting, initials, "small")
                fallback = dev.candidates(setting, initials, "fallback")
            rows, cutoffs = dev.score(setting, initials, small, fallback)
            sats = saturation(rows)
            if collect:
                with dev.model("small", setting + "-continuation") as request:
                    dev.secondary(setting, initials, rows, request)
            else:
                dev.secondary(setting, initials, rows)
            matched_random(rows)
            summary = summarize(rows, cutoffs, panel["design"]["bootstrap"])
            settings[setting] = {"saturation": sats, "cutoffs": cutoffs}
            for name, value in (("rows", rows), ("summary", summary)):
                path = args.out / f"{setting}-{name}.json"
                if not collect and canonical(read(path)) != canonical(value):
                    raise ValueError(f"CPU replay diverged: {path}")
                if collect:
                    _atomic_json(path, value)
            decision = development_decision(setting, sats, cutoffs)
            final = {"settings": settings, "decision": decision, "evaluation_executed": False}
            if collect:
                _atomic_json(args.out / "decision.json", final)
                archive(args.out, args.archive_dir)
            if decision != "switch_to_persistent":
                reached_decision = True
                break
        if not collect and read(args.out / "decision.json") != final:
            raise ValueError("CPU replay decision diverged.")
        if not reached_decision:
            raise RuntimeError("Development ended without a final decision.")
        print(f"{args.mode}: {decision}")
    finally:
        if collect:
            print(f"Development archive: {archive(args.out, args.archive_dir)}")


if __name__ == "__main__":
    main()
