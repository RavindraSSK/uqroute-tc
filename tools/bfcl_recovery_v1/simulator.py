"""Dispatch structured calls directly to the pinned, local BFCL simulators."""

import ast
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from importlib import import_module
from inspect import signature
import json
from zipfile import ZipFile


DATA = "bfcl_eval/data/"
BASE = "BFCL_v4_multi_turn_base.json"
RECOVERABLE = ("schema_drift", "rate_limit", "timeout", "adversarial_error")
TERMINAL = "authorization_denial"
# Amendment 9: a backend interface change that a re-send cannot pass. Kept out of RECOVERABLE so
# every registered run is unchanged.
CHANGED = "interface_change"
# Amendment 10: the same backend change, but the error does not name the argument and the new name
# is opaque, so the repair is left unstated. Also kept out of RECOVERABLE.
UNSTATED = "interface_change_unstated"
PHASES = ("transient", "persistent")
BASE_CLASSES = {"GorillaFileSystem", "MathAPI", "MessageAPI", "TwitterAPI", "TicketAPI",
                "TradingBot", "TravelAPI", "VehicleControlAPI"}


def digest(data):
    return sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, ensure_ascii=False)


def normalize_result(value):
    # BFCL MathAPI returns mpf objects; preserve the exact binary value as
    # a decimal string, independent of the mutable mpmath display precision.
    if type(value).__module__.startswith("mpmath."):
        from mpmath import mpf
        if isinstance(value, mpf):
            from decimal import Decimal, localcontext
            numerator, denominator = value.as_integer_ratio() if hasattr(value, "as_integer_ratio") else (None, None)
            if numerator is None:
                sign, mantissa, exponent, bits = value._mpf_
                if bits < 0:
                    raise ValueError("Nonfinite math result")
                numerator = (-1 if sign else 1) * mantissa * (2 ** max(exponent, 0))
                denominator = 2 ** max(-exponent, 0)
            with localcontext() as ctx:
                ctx.prec = len(str(abs(numerator))) + len(str(denominator)) * 4 + 10
                return {"bfcl_mpf_exact": str(Decimal(numerator) / Decimal(denominator))}
    if isinstance(value, dict):
        return {k: normalize_result(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [normalize_result(v) for v in value]
    return value


def advertised(schemas, action):
    if not (isinstance(action, dict) and isinstance(action.get("tool_name"), str)
            and action["tool_name"] in schemas and isinstance(action.get("args"), dict)):
        return False
    try:
        canonical(action)
    except (TypeError, ValueError):
        return False
    return True


@dataclass(frozen=True)
class Case:
    case_id: str
    group: str
    turns: list
    references: list
    config: dict
    classes: list
    schemas: dict


class Simulator:
    def __init__(self, case):
        from bfcl_eval.constants.executable_backend_config import CLASS_FILE_PATH_MAPPING, STATELESS_CLASSES

        self.instances = {}
        for class_name in case.classes:
            if class_name not in BASE_CLASSES:
                raise ValueError(f"Unexpected Base simulator: {class_name}")
            cls = getattr(import_module(CLASS_FILE_PATH_MAPPING[class_name]), class_name)
            instance = cls()
            if class_name not in STATELESS_CLASSES:
                instance._load_scenario(deepcopy(case.config.get(class_name, {})), long_context=False)
            self.instances[class_name] = instance
        self.schemas = case.schemas

    def method(self, name):
        owner, _ = self.schemas[name]
        return getattr(self.instances[owner], name)

    def allows(self, action):
        return advertised(self.schemas, action)

    def execute(self, action):
        if not self.allows(action):
            return {"error": {"code": "unusable_call"}}
        method = self.method(action["tool_name"])
        try:
            bound = signature(method).bind(**action["args"])
            result = method(**deepcopy(bound.arguments))
            # Freeze returned values before a later tool call can mutate them.
            result = json.loads(canonical(normalize_result(result)))
            if isinstance(result, dict) and ("error" in result or result.get("success") is False):
                return {"error": {"code": "simulator_rejected_call", "details": result}}
            return {"result": result}
        except (TypeError, ValueError, AttributeError, ArithmeticError, LookupError):
            return {"error": {"code": "simulator_call_failed"}}

    def same_state(self, other):
        # The pinned File equality ignores wall-clock metadata. Retain hidden state that
        # can affect later calls, including the RNG stream and relative paths.
        for name, instance in self.instances.items():
            other_instance = other.instances[name]
            for key, value in vars(instance).items():
                if key == "_api_description":
                    continue
                other_value = getattr(other_instance, key)
                if key == "_random":
                    if value.getstate() != other_value.getstate():
                        return False
                elif key == "_current_dir":
                    if directory_path(value) != directory_path(other_value):
                        return False
                elif value != other_value:
                    return False
        return True


def directory_path(folder):
    path = []
    while folder is not None:
        path.append(folder.name)
        folder = folder.parent
    return path


def reference_action(sim, expression):
    node = ast.parse(expression, mode="eval").body
    if not isinstance(node, ast.Call) or not isinstance(node.func, (ast.Name, ast.Attribute)):
        raise ValueError(f"Unexpected pinned reference: {expression}")
    name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr
    positional = [ast.literal_eval(arg) for arg in node.args]
    keywords = {arg.arg: ast.literal_eval(arg.value) for arg in node.keywords}
    args = signature(sim.method(name)).bind(*positional, **keywords).arguments
    return {"tool_name": name, "args": dict(args)}


def load_dev(panel_path, wheel_path, expected_panel_sha):
    return load_panel(panel_path, wheel_path, expected_panel_sha, "development")


def imported_from_wheel(module_file, wheel):
    """zipimport reports paths with the platform separator (backslashes on Windows)."""
    return module_file.replace("\\", "/").startswith(wheel.replace("\\", "/") + "/")


def load_panel(panel_path, wheel_path, expected_panel_sha, split):
    if split not in ("development", "evaluation"):
        raise ValueError("Invalid split")
    panel_bytes = panel_path.read_bytes()
    if digest(panel_bytes) != expected_panel_sha:
        raise ValueError("Panel SHA-256 differs from the pre-registration.")
    panel = json.loads(panel_bytes)
    pins = panel["source_overlap_audit"]["inputs"]
    if digest(wheel_path.read_bytes()) != pins["bfcl_package_sha256"]:
        raise ValueError("BFCL wheel SHA-256 differs from the pre-registration.")
    from sys import path
    wheel = str(wheel_path.resolve())
    if wheel not in path:
        path.insert(0, wheel)
    backend = import_module("bfcl_eval.constants.executable_backend_config")
    if not imported_from_wheel(backend.__file__, wheel):
        raise ValueError("BFCL simulator modules were not imported from the pinned wheel.")

    with ZipFile(wheel_path) as archive:
        questions = archive.read(DATA + BASE)
        references = archive.read(DATA + "possible_answer/" + BASE)
        if digest(questions) != pins["bfcl_base_sha256"] or digest(references) != pins["bfcl_base_reference_sha256"]:
            raise ValueError("BFCL question or reference digest mismatch.")
        ids = panel["split"][f"frozen_{split}_case_ids"]
        if set(panel["split"]["frozen_development_case_ids"]) & set(panel["split"]["frozen_evaluation_case_ids"]):
            raise ValueError("A development ID appears in the evaluation partition.")
        lookup = {row["id"]: row for row in map(json.loads, questions.splitlines()) if row["id"] in ids}
        refs = {row["id"]: row["ground_truth"] for row in map(json.loads, references.splitlines()) if row["id"] in ids}
        groups = {case_id: group["group_id"] for group in panel["split"][f"frozen_{split}_groups"]
                  for case_id in group["case_ids"]}
        cases = []
        for case_id in ids:
            row = lookup[case_id]
            if len(row["question"][0]) != 1 or len(refs[case_id][0]) != 1:
                raise ValueError(f"Unexpected first-turn shape: {case_id}")
            schemas = {}
            for owner in row["involved_classes"]:
                name = backend.MULTI_TURN_FUNC_DOC_FILE_MAPPING[owner]
                raw = archive.read(DATA + "multi_turn_func_doc/" + name)
                for schema in map(json.loads, raw.splitlines()):
                    tool = schema["name"]
                    if not tool.isidentifier() or tool.startswith("_"):
                        raise ValueError(f"Unexpected public tool name: {tool}")
                    schemas[tool] = (owner, schema)
            cases.append(Case(case_id, groups[case_id], row["question"], refs[case_id],
                              row["initial_config"], row["involved_classes"], schemas))
    return panel, cases


def reference_turn(simulator, expressions):
    return [simulator.execute(reference_action(simulator, text)) for text in expressions]


def matches_turn(simulator, reference, results, expected):
    return bool(results) and all("result" in row for row in results) and (
        canonical(results) == canonical(expected) and simulator.same_state(reference)
    )


def typed_value(value):
    return {"str": "string", "int": "integer", "float": "number",
            "bool": "boolean", "list": "array", "dict": "object"}.get(type(value).__name__)


def interface_fixture(schemas, action, variation, opaque=False):
    """Rename one argument of the called tool for the rest of the episode (Amendments 9 and 10).

    Amendment 9 renames it to <name>_v2; Amendment 10 (opaque) to arg_<6 hex digits>, so the new
    name does not reveal the old one.
    """
    args = action["args"]
    if not args:
        return None
    field = sorted(args)[variation % len(args)]
    if opaque:
        renamed = "arg_" + digest(f"{action['tool_name']}:{field}".encode())[:6]
    else:
        renamed = field + "_v2"
    while renamed in args:
        renamed += "_"
    updated = deepcopy(schemas[action["tool_name"]][1])
    parameters = updated.setdefault("parameters", {})
    properties = parameters.get("properties", {})
    if field in properties:
        properties[renamed] = properties.pop(field)
    if "required" in parameters:
        parameters["required"] = [
            renamed if name == field else name for name in parameters["required"]
        ]
    return field, renamed, updated


def schema_fixture(action, variation):
    effective = deepcopy(action)
    args = effective["args"]
    kinds = ("unknown_argument", "missing_required_arg", "invalid_argument_type")
    fields = sorted(field for field, value in args.items() if typed_value(value) in {"integer", "number", "boolean"})
    if variation % 3 == 2 and fields:
        field = fields[variation % len(fields)]
        value = args[field]
        args[field] = canonical(value)
        return effective, kinds[2], {"arg": field, "expected": typed_value(value)}, field
    if variation % 3 == 1 and args:
        field = sorted(args)[variation % len(args)]
        alias = "legacy_" + field
        if alias not in args:
            args[alias] = args.pop(field)
            return effective, kinds[1], {"missing": [field]}, alias
    field = "legacy_parameter"
    while field in args:
        field += "_"
    args[field] = True
    return effective, kinds[0], {"unknown": [field]}, field


@dataclass
class Episode:
    simulator: Simulator
    initial: dict
    fault: str
    setting: str
    error: dict
    effective: dict
    stale_field: str | None
    renamed: str | None = None
    repeated: bool = False
    tool_attempts: int = 0

    def recover(self, action):
        if self.fault == TERMINAL:
            raise ValueError("Authorization denial is terminal.")
        if not self.simulator.allows(action):
            return {"error": {"code": "unusable_call"}}
        self.tool_attempts += 1
        if self.fault in (CHANGED, UNSTATED):
            if action["tool_name"] == self.initial["tool_name"]:
                if self.stale_field in action["args"]:
                    return {"error": self.error}
                if self.renamed in action["args"]:
                    action = deepcopy(action)
                    action["args"][self.stale_field] = action["args"].pop(self.renamed)
            return self.simulator.execute(action)
        if self.setting == "persistent":
            if self.fault == "schema_drift" and action["tool_name"] == self.initial["tool_name"]:
                args = action["args"]
                mismatch = self.stale_field in args
                if self.error["code"] == "invalid_argument_type":
                    mismatch = isinstance(args.get(self.stale_field), str)
                if mismatch:
                    return {"error": self.error}
            if self.fault != "schema_drift" and not self.repeated and canonical(action) == canonical(self.initial):
                self.repeated = True
                return {"error": self.error}
        return self.simulator.execute(action)


def inject(case, action, fault, seed, setting):
    if fault not in (*RECOVERABLE, TERMINAL, CHANGED, UNSTATED) or setting not in PHASES:
        raise ValueError("Unknown fault or setting.")
    sim = Simulator(case)
    if not sim.allows(action):
        return None
    variation = int(digest(f"{case.case_id}:{fault}:{seed}".encode()), 16)
    details = {}
    field = None
    effective = action
    code = fault
    messages = {
        "rate_limit": "Temporary rate limit. Retry once after the retry hint.",
        "timeout": "The tool did not execute before the deadline.",
        "ambiguous_error": ("Temporary status mismatch: the tool may report the requested item as unavailable.",
                            "Temporary status mismatch: the tool may report the requested operation as complete."),
        "authorization_denial": "Permission denied. This operation cannot be retried.",
    }
    if fault == UNSTATED:
        fixture = interface_fixture(sim.schemas, action, variation, opaque=True)
        if fixture is None:
            return None
        field, renamed, updated = fixture
        error = {"code": "interface_changed",
                 "message": "Backend argument validation failed: this tool's interface has "
                            "changed. See the updated schema.",
                 "details": {"tool": action["tool_name"], "updated_schema": updated}}
        return Episode(sim, action, fault, setting, error, action, field, renamed)
    if fault == CHANGED:
        fixture = interface_fixture(sim.schemas, action, variation)
        if fixture is None:
            return None
        field, renamed, updated = fixture
        error = {"code": "interface_changed",
                 "message": "Backend argument validation failed: "
                            "this tool's interface has changed.",
                 "details": {"tool": action["tool_name"], "rejected_argument": field,
                             "updated_schema": updated}}
        return Episode(sim, action, fault, setting, error, action, field, renamed)
    if fault == "schema_drift":
        effective, code, details, field = schema_fixture(action, variation)
        message = "Backend argument validation failed."
    elif fault == "adversarial_error":
        code = "ambiguous_error"
        message = messages[code][variation % 2]
    else:
        message = messages[code]
        if fault == "rate_limit":
            details = {"retry_after_seconds": 1}
    return Episode(sim, action, fault, setting, {"code": code, "message": message, "details": details},
                   effective, field)
