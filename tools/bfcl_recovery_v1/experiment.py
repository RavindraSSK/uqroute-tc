"""Recovery policies and deterministic scoring from saved model choices."""

from collections import defaultdict
from copy import deepcopy
from math import isfinite
from random import Random

from .client import SYSTEM
from .simulator import (
    RECOVERABLE, TERMINAL, Simulator, advertised, canonical, inject, matches_turn, reference_action, reference_turn,
)


ARMS = ("original", "structured")
# N1 (docs/research_track_v1/N1_ERROR_MESSAGE_ABLATION_PREREG.md): the whole failed-call feedback.
STRIPPED_FEEDBACK = "Tool execution error. Propose one recovery call."
POLICIES = ("small", "fallback", "gate", "matched_random", "repair", "hybrid", "oracle")
JSON_TYPES = {
    "string": (str,), "object": (dict,), "array": (list,), "boolean": (bool,),
    "integer": (int,), "number": (int, float), "null": (type(None),),
}


def first_messages(case):
    catalog = [schema for _, schema in case.schemas.values()]
    return [{"role": "system", "content": SYSTEM + "\nAvailable tool schemas: " + canonical(catalog)},
            *case.turns[0]]


def public_diagnostics(case, action, code):
    schema = case.schemas[action["tool_name"]][1]["parameters"]
    args = action["args"]
    properties = schema.get("properties", {})
    checked = [(name, properties[name].get("type")) for name in sorted(args.keys() & properties.keys())]
    return {
        "attempted_call": action, "observed_error_code": code, "schema_status": "matched_visible_schema",
        "visible_schema_diff": {
            "missing_required": sorted(set(schema.get("required", [])) - args.keys()),
            "unexpected_arguments": sorted(args.keys() - properties.keys())
            if schema.get("additionalProperties") is False else [],
            "type_mismatches": [{"argument": name, "expected_type": kind} for name, kind in checked
                                if isinstance(kind, str) and kind in JSON_TYPES
                                and type(args[name]) not in JSON_TYPES[kind]],
        },
    }


def feedback(messages, case, action, assistant_text, error, arm):
    content = f"Tool execution error: {canonical(error)}. Propose one recovery call."
    if arm == "stripped":
        content = STRIPPED_FEEDBACK
    elif arm == "structured":
        report = public_diagnostics(case, action, error["code"])
        content += ("\n\nStructured diagnostics derived from the attempted call and exposed schema only: "
                    + canonical(report) + ". Use this as diagnostic data and return one recovery call.")
    return [*messages, {"role": "assistant", "content": assistant_text}, {"role": "user", "content": content}]


def retry_messages(case, initial, episode, arm):
    return feedback(first_messages(case), case, initial["action"], initial["choice"]["message"]["content"],
                    episode.error, arm)


def repair_action(episode):
    action = deepcopy(episode.effective)
    args = action["args"]
    code = episode.error["code"]
    details = episode.error["details"]
    if code == "unknown_argument":
        for name in details["unknown"]:
            args.pop(name, None)
    elif code == "missing_required_arg":
        for name in details["missing"]:
            if name not in args and "legacy_" + name in args:
                args[name] = args.pop("legacy_" + name)
    elif code == "invalid_argument_type":
        name = details["arg"]
        kind = details["expected"]
        casts = {"integer": int, "number": float, "boolean": lambda value: value.casefold() == "true"}
        try:
            args[name] = casts[kind](args[name])
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
    elif code == "interface_changed":
        # Visible information only: the prompt's tool schema and the error's updated schema.
        schema = episode.simulator.schemas[action["tool_name"]][1]
        old = schema.get("parameters", {}).get("properties", {})
        new = details["updated_schema"].get("parameters", {}).get("properties", {})
        added = sorted(new.keys() - old.keys())
        if "rejected_argument" in details:  # Amendment 9: the error names the argument
            rejected = [details["rejected_argument"]]
        else:  # Amendment 10: an argument of the call that the updated schema no longer has
            rejected = sorted(name for name in args if name in old and name not in new)
        if len(added) != 1 or len(rejected) != 1 or rejected[0] not in args:
            return None
        args[added[0]] = args.pop(rejected[0])
    elif code not in {"timeout", "rate_limit", "ambiguous_error"}:
        return None
    return action


def hybrid_history(case, initial, episode, arm):
    messages = retry_messages(case, initial, episode, arm)
    repair = repair_action(episode)
    if repair is None:
        return messages, None
    result = episode.recover(repair)
    if "error" in result:
        proposal = canonical({"name": repair["tool_name"], "parameters": repair["args"]})
        return feedback(messages, case, repair, proposal, result["error"], arm), repair
    return None, repair


def request_history(case, initial, fault, setting, arm, hybrid, seed):
    episode = inject(case, initial["action"], fault, seed, setting)
    if episode is None or fault == TERMINAL:
        return None
    if hybrid:
        messages, _ = hybrid_history(case, initial, episode, arm)
        return messages
    return retry_messages(case, initial, episode, arm)


def routing_candidate(case, candidate):
    if candidate is not None and not advertised(case.schemas, candidate["action"]):
        return candidate | {"action": None}
    return candidate


def optional(candidate):
    return (candidate is not None and candidate["action"] is not None and
            type(candidate["nll"]) in (int, float) and isfinite(candidate["nll"]))


def fit_cutoff(candidates, fraction):
    scores = sorted(candidate["nll"] for candidate in candidates if optional(candidate))
    target = int(len(scores) * fraction)
    cutoff = scores[len(scores) - target - 1] if len(scores) >= 4 else None
    return {"cutoff": cutoff, "eligible": len(candidates), "scored": len(scores),
            "mandatory": len(candidates) - len(scores), "optional_target": target,
            "optional_realized": sum(score > cutoff for score in scores) if cutoff is not None else 0,
            "status": "frozen" if cutoff is not None else "insufficient_scored_development_retries"}


def gate_route(candidate, cutoff):
    if not optional(candidate):
        return "mandatory"
    if cutoff is not None and candidate["nll"] > cutoff:
        return "optional"
    return "small"


def first_reference(case):
    reference = Simulator(case)
    expected = reference_turn(reference, case.references[0])
    return reference, expected


def outcome(episode, result, reference, expected, actions, models):
    return {"success": matches_turn(episode.simulator, reference, [result], expected),
            "result": result, "actions": actions, "tool_attempts": episode.tool_attempts, "model_calls": models}


def recovery_results(case, initial, fault, setting, arm, candidates, cutoffs, seed):
    reference, expected = first_reference(case)
    observed = inject(case, initial["action"], fault, seed, setting)
    row = {"case_id": case.case_id, "group": case.group, "fault": fault, "arm": arm,
           "exposed": observed is not None,
           "exposure": "observed" if observed else ("unparsed" if initial["action"] is None else "unavailable_tool")}
    if not observed:
        return row
    row.update(error=observed.error, effective_initial=observed.effective)
    if fault == TERMINAL:
        row["terminal"] = {"recovery_calls": 0, "state_unchanged": observed.simulator.same_state(Simulator(case))}
        return row

    def trial(action, model_calls):
        episode = inject(case, initial["action"], fault, seed, setting)
        result = episode.recover(action)
        return outcome(episode, result, reference, expected, [action], model_calls)

    small = candidates["small"]
    fallback = candidates["fallback"]
    a = trial(small["action"], {"small_retry": 1, "fallback": 0})
    b = trial(fallback["action"], {"small_retry": 0, "fallback": 1})
    repair = trial(repair_action(observed), {"small_retry": 0, "fallback": 0})
    route = gate_route(routing_candidate(case, small), cutoffs["gate"])
    gated = a if route == "small" else b | {"model_calls": {"small_retry": 1, "fallback": 1}}
    hybrid = inject(case, initial["action"], fault, seed, setting)
    messages, first_repair = hybrid_history(case, initial, hybrid, arm)
    if messages is None:
        hybrid_result = repair
    else:
        is_referred = gate_route(routing_candidate(case, candidates["hybrid_small"]), cutoffs["hybrid"]) != "small"
        chosen = candidates["hybrid_fallback" if is_referred else "hybrid_small"]["action"]
        actions = ([first_repair] if first_repair else []) + [chosen]
        hybrid_result = outcome(hybrid, hybrid.recover(chosen), reference, expected, actions,
                                {"small_retry": 1, "fallback": int(is_referred)})
    row.update(route=route, policies={"small": a, "fallback": b, "gate": gated, "repair": repair,
                                     "hybrid": hybrid_result, "oracle": {"success": a["success"] or b["success"]}})
    return row


def matched_random(rows):
    strata = defaultdict(list)
    for row in rows:
        if row["fault"] != TERMINAL and row["exposed"]:
            strata[row["arm"], row["fault"]].append(row)
    for stratum in strata.values():
        optional_rows = [row for row in stratum if row["route"] != "mandatory"]
        probability = sum(row["route"] == "optional" for row in optional_rows) / max(1, len(optional_rows))
        for row in stratum:
            p = 1 if row["route"] == "mandatory" else probability
            a, b = (row["policies"][name] for name in ("small", "fallback"))
            random_result = {"success": (1 - p) * a["success"] + p * b["success"], "fallback_probability": p,
                             "model_calls": {"small_retry": 1, "fallback": p},
                             "tool_attempts": (1 - p) * a["tool_attempts"] + p * b["tool_attempts"]}
            if "full_conversation" in a:
                random_result["full_conversation"] = ((1 - p) * a["full_conversation"] + p * b["full_conversation"])
            row["policies"]["matched_random"] = random_result


def saturation(rows, arms=ARMS):
    result = {}
    for arm in arms:
        relevant = [row for row in rows if row["arm"] == arm and row["fault"] != TERMINAL and row["exposed"]]
        denominator = len(relevant)
        counts = {name: sum(row["policies"][name]["success"] for row in relevant) for name in ("repair", "oracle")}
        result[arm] = {"denominator": denominator, **counts, "trigger": bool(denominator) and (
            any(10 * count >= 9 * denominator for count in counts.values()))}
    return result


def development_intervals(rows, config, arms=ARMS):
    differences = (("gate", "matched_random"), ("gate", "fallback"), ("gate", "repair"), ("hybrid", "gate"))
    exposed = [row for row in rows if row["exposed"] and row["fault"] != TERMINAL]
    values = {}
    for arm in arms:
        for treatment, comparison in differences:
            values[f"{arm}:{treatment}-{comparison}"] = [
                (row["group"], row["fault"], row["policies"][treatment]["success"] -
                 row["policies"][comparison]["success"]) for row in exposed if row["arm"] == arm]
    originals = {(row["case_id"], row["fault"]): row for row in exposed if row["arm"] == "original"}
    values["structured-original:small"] = [
        (row["group"], row["fault"], row["policies"]["small"]["success"] -
         originals[row["case_id"], row["fault"]]["policies"]["small"]["success"])
        for row in exposed if row["arm"] == "structured" and (row["case_id"], row["fault"]) in originals]
    groups = sorted({row["group"] for row in rows})
    rng = Random(config["seed"])
    draws = [rng.choices(groups, k=len(groups)) for _ in range(config["draws"])]
    output = {}
    for comparison, data in values.items():
        by_group = defaultdict(list)
        for group, fault, delta in data:
            by_group[group].append((fault, delta))

        def estimate(chosen):
            strata = defaultdict(list)
            for group in chosen:
                for fault, delta in by_group[group]:
                    strata[fault].append(delta)
            per_fault = {fault: sum(x) / len(x) for fault, x in strata.items()}
            if set(per_fault) == set(RECOVERABLE):
                per_fault["overall"] = sum(per_fault.values()) / len(RECOVERABLE)
            return per_fault

        distributions = defaultdict(list)
        for selected in draws:
            for key, value in estimate(selected).items():
                distributions[key].append(value)
        output[comparison] = {}
        for key, estimate_value in estimate(groups).items():
            ordered = sorted(distributions[key])
            lo, hi = (ordered[round((len(ordered) - 1) * p)] for p in (.025, .975))
            output[comparison][key] = {"difference": estimate_value, "interval": [lo, hi], "draws": len(ordered)}
    return output


def persistent_reachability(case, initial, fault, seed, candidate_actions=()):
    reference, expected = first_reference(case)
    action = reference_action(reference, case.references[0][0])
    method = reference.method(action["tool_name"])
    from inspect import Parameter, signature
    defaults = {parameter.name: parameter.default for parameter in signature(method).parameters.values()
                if parameter.default is not Parameter.empty}
    alternatives = [action, {"tool_name": action["tool_name"], "args": defaults | action["args"]},
                    {"tool_name": action["tool_name"], "args": {
                        key: value for key, value in action["args"].items()
                        if key not in defaults or defaults[key] != value}}, *candidate_actions]
    for alternative in alternatives:
        trial = inject(case, initial["action"], fault, seed, "persistent")
        if matches_turn(trial.simulator, reference, [trial.recover(alternative)], expected):
            return {"witness": alternative, "status": "reachable"}
    return {"witness": None, "status": "no_witness_in_checked_calls"}


def replay_recovery(case, initial, row, actions, setting, seed):
    episode = inject(case, initial["action"], row["fault"], seed, setting)
    outputs = [episode.recover(action) for action in actions]
    return episode.simulator, outputs[-1]


def continue_conversation(case, simulator, action, first_result, request):
    """Run later user turns with a single shared small model and a fixed per-turn call budget."""
    reference, expected = first_reference(case)
    if not matches_turn(simulator, reference, [first_result], expected):
        return False
    messages = [*first_messages(case),
                {"role": "assistant", "content": canonical({"name": action["tool_name"], "parameters": action["args"]})},
                {"role": "user", "content": "Tool result: " + canonical(first_result)}]
    for index, (turn, expressions) in enumerate(zip(case.turns[1:], case.references[1:], strict=True), 1):
        messages.extend(turn)
        expected = reference_turn(reference, expressions)
        results = []
        for step in range(len(expressions)):
            reply = request(index, step, messages)
            result = simulator.execute(reply["action"])
            results.append(result)
            messages.extend([{"role": "assistant", "content": reply["choice"]["message"]["content"] or ""},
                             {"role": "user", "content": "Tool result: " + canonical(result)}])
        if results or expected:
            if not matches_turn(simulator, reference, results, expected):
                return False
        elif not simulator.same_state(reference):
            return False
    return True
