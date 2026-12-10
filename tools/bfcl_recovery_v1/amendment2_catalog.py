"""Export only frozen development prompt histories from verified checkpoints."""

import argparse
import ast
import json
import re
from pathlib import Path
from zipfile import ZipFile

from .run import ROOT, read
from .simulator import digest

def development_ids():
    bfcl = read(ROOT / "config/bfcl_multiturn_panel_v1.json")["split"]
    notebook = read(ROOT / "notebooks/UQRoute_TC_Main_Experiments_Kaggle.ipynb")
    source = next(cell["source"] for cell in notebook["cells"] if cell["id"] == "frozen-inputs")
    syntax = ast.parse("".join(source))
    assignment = next(node for node in syntax.body if isinstance(node, ast.Assign)
                      and any(isinstance(t, ast.Name) and t.id == "SOURCES" for t in node.targets))
    toolmisuse = json.loads(ast.literal_eval(assignment.value)["panels.json"])
    return {
        "bfcl": set(bfcl["frozen_development_case_ids"]),
        "toolmisusebench": {row["task_id"] for row in toolmisuse["development"]},
    }


def validate_catalog(catalog):
    ids = development_ids()
    if catalog.keys() != ids.keys():
        raise ValueError("The catalog must contain BFCL and ToolMisuseBench development prompts.")
    for benchmark, rows in catalog.items():
        keys = {(row["case_id"], row["prompt_id"]) for row in rows}
        if len(keys) != len(rows) or {case for case, _ in keys} != ids[benchmark]:
            raise ValueError(f"{benchmark} catalog must cover exactly the frozen development IDs.")
        if any(not row["messages"] or any(
            msg.get("role") not in {"system", "user", "assistant"} or
            not isinstance(msg.get("content"), str) for msg in row["messages"]
        ) for row in rows):
            raise ValueError(f"Invalid chat messages in {benchmark}.")


def export_catalog(bfcl, toolmisusebench, output):
    sources = {
        "bfcl": (bfcl, read(ROOT / "docs/evidence/bfcl_development_v1.json")["archive_sha256"]),
        "toolmisusebench": (
            toolmisusebench, read(ROOT / "docs/evidence/toolmisusebench_structured_feedback_v1.json")
            ["archive"]["sha256"],
        ),
    }
    plans = {
        "bfcl": (
            (r"calls/initial/([^/]+)\.json", "initial"),
            (r"calls/((?:transient|persistent)/(?:small|fallback))/([^/]+)/(.+)\.json", None),
            (r"calls/((?:transient|persistent)/continuation)/([^/]+)/(.+)\.json", None),
        ),
        "toolmisusebench": (
            (r"development_initial/([^/]+)\.json", "initial"),
            (r"development_retry_control/([^/]+)\.json", "retry/original"),
        ),
    }
    catalog = {}
    ids = development_ids()
    for benchmark, (path, expected_hash) in sources.items():
        if digest(path.read_bytes()) != expected_hash:
            raise ValueError(f"{benchmark} archive does not match verified evidence.")
        rows = []
        with ZipFile(path) as archive:
            for name in sorted(archive.namelist()):
                for pattern, prompt_id in plans[benchmark]:
                    match = re.fullmatch(pattern, name)
                    if match is None:
                        continue
                    if prompt_id is None:
                        stage_role, case_id, context = match.groups()
                        stable_id = f"{stage_role}/{context}"
                    else:
                        case_id, = match.groups()
                        stable_id = prompt_id
                    if case_id not in ids[benchmark]:
                        raise ValueError(f"{benchmark} non-development case ID: {case_id}")
                    record = json.loads(archive.read(name))
                    if record.get("task_id", case_id) != case_id:
                        raise ValueError(f"{benchmark} case ID does not match its checkpoint path.")
                    if record["messages"]:
                        rows.append({"case_id": case_id, "prompt_id": stable_id,
                                     "messages": record["messages"]})
                    break
        catalog[benchmark] = sorted(rows, key=lambda row: (row["case_id"], row["prompt_id"]))
    validate_catalog(catalog)
    content = (json.dumps(catalog, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(content)
    checksum = digest(content)
    output.with_suffix(output.suffix + ".sha256").write_text(
        f"{checksum}  {output.name}\n", encoding="utf-8", newline="\n",
    )
    return checksum


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bfcl-development", type=Path, required=True)
    parser.add_argument("--toolmisusebench-archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("development-prompts.json"))
    args = parser.parse_args()
    print(export_catalog(args.bfcl_development, args.toolmisusebench_archive, args.output))


if __name__ == "__main__":
    main()
