"""Read the saved model calls of the UQRoute-TC runs, one flat record per call.

Every request the experiments sent to a model is kept, with its response, in a zip archive next to
the run's evidence (`calls/<key>.json` plus a `.sha256` sidecar per record). This module reads
them without the experiment code:

    from tools.release.calls import ARCHIVES, records
    for call in records(ARCHIVES["pairA-eval"]["path"]):
        print(call["role"], call["fault"], call["model"], call["nll"], call["action"])

    python -m tools.release.calls export --out dist/calls     # one JSON Lines file per archive

Record fields: archive, key, source (bfcl | toolmisusebench), setting (transient | persistent |
None), role (initial | small | fallback | continuation | retry), case_id, fault, arm, variant,
state, step, model, messages, response_text, action (parsed tool call or None), nll (mean token
NLL of the visible tokens, or None), seconds, usage, token_evidence; and top-token log
probabilities when keep_logprobs is set.
"""

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence"

# id: archive, split, study, small model, fallback model, registration tag of the plan it ran under
ARCHIVES = {
    "original-eval": {
        "path": EVIDENCE / "original/uqroute_bfcl_evaluation.zip",
        "split": "evaluation",
        "study": "Original study (results v1)",
        "models": ["Qwen/Qwen2.5-7B-Instruct", "Qwen/Qwen2.5-14B-Instruct-AWQ"],
        "tag": "project revision feb557341a9b97d88699beb9a066cae28fc29048 (before git tags)",
    },
    "pairA-dev": {
        "path": EVIDENCE / "amendment6/dev/A/A-calls.zip",
        "split": "development",
        "study": "Pair A",
        "models": ["Qwen/Qwen3-8B", "Qwen/Qwen3-32B-AWQ"],
        "tag": "prereg-amendment-6",
    },
    "pairB-dev": {
        "path": EVIDENCE / "amendment6/dev/B/B-calls.zip",
        "split": "development",
        "study": "Pair B",
        "models": ["meta-llama/Llama-3.1-8B-Instruct", "google/gemma-3-27b-it"],
        "tag": "prereg-amendment-6",
    },
    "pairA-eval": {
        "path": EVIDENCE / "amendment6/eval/A/A-calls.zip",
        "split": "evaluation",
        "study": "Pair A",
        "models": ["Qwen/Qwen3-8B", "Qwen/Qwen3-32B-AWQ"],
        "tag": "freeze-cutoff-pair-a",
    },
    "pairB-eval": {
        "path": EVIDENCE / "amendment6/eval/B/B-calls.zip",
        "split": "evaluation",
        "study": "Pair B",
        "models": ["meta-llama/Llama-3.1-8B-Instruct", "google/gemma-3-27b-it"],
        "tag": "freeze-cutoff-pair-b",
    },
    "pairC-eval": {
        "path": EVIDENCE / "amendment7/eval/C/C-calls.zip",
        "split": "evaluation",
        "study": "Pair C (Amendment 7)",
        "models": ["Qwen/Qwen3-8B", "Qwen/Qwen2.5-72B-Instruct-AWQ"],
        "tag": "prereg-amendment-7",
    },
    "n1-dev": {
        "path": EVIDENCE / "n1/dev/n1-dev-calls.zip",
        "split": "development",
        "study": "N1 stripped error text",
        "models": ["Qwen/Qwen3-8B", "Qwen/Qwen3-32B-AWQ"],
        "tag": "prereg-n1",
    },
    "n1-eval": {
        "path": EVIDENCE / "n1/eval/n1-eval-calls.zip",
        "split": "evaluation",
        "study": "N1 stripped error text",
        "models": ["Qwen/Qwen3-8B", "Qwen/Qwen3-32B-AWQ"],
        "tag": "freeze-cutoff-n1",
    },
    "a9-dev": {
        "path": EVIDENCE / "amendment9/dev/A9-dev-calls.zip",
        "split": "development",
        "study": "Amendment 9 changed-call fault",
        "models": ["Qwen/Qwen3-8B", "Qwen/Qwen3-32B-AWQ"],
        "tag": "prereg-amendment-9",
    },
    "a9-eval": {
        "path": EVIDENCE / "amendment9/eval/A9-calls.zip",
        "split": "evaluation",
        "study": "Amendment 9 changed-call fault",
        "models": ["Qwen/Qwen3-8B", "Qwen/Qwen3-32B-AWQ"],
        "tag": "prereg-amendment-9",
    },
    "a10-dev": {
        "path": EVIDENCE / "amendment10/dev/A10-dev-calls.zip",
        "split": "development",
        "study": "Amendment 10 unstated interface change",
        "models": ["Qwen/Qwen3-8B", "Qwen/Qwen3-32B-AWQ"],
        "tag": "prereg-amendment-10",
    },
    "a10-eval": {
        "path": EVIDENCE / "amendment10/eval/A10-calls.zip",
        "split": "evaluation",
        "study": "Amendment 10 unstated interface change",
        "models": ["Qwen/Qwen3-8B", "Qwen/Qwen3-32B-AWQ"],
        "tag": "prereg-amendment-10",
    },
    "a11-dev": {
        "path": EVIDENCE / "amendment11/dev/A11-dev-calls.zip",
        "split": "development",
        "study": "Amendment 11 re-planning fallback",
        "models": ["Qwen/Qwen3-8B", "Qwen/Qwen3-32B-AWQ"],
        "tag": "prereg-amendment-11",
    },
    "a11-eval": {
        "path": EVIDENCE / "amendment11/eval/A11-calls.zip",
        "split": "evaluation",
        "study": "Amendment 11 re-planning fallback",
        "models": ["Qwen/Qwen3-8B", "Qwen/Qwen3-32B-AWQ"],
        "tag": "prereg-amendment-11",
    },
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def parse_key(key):
    """Split a call key into named parts. Unknown shapes raise rather than mislabel."""
    parts = key.split("/")
    out = dict.fromkeys(
        ("source", "setting", "role", "case_id", "fault", "arm", "variant", "state", "step")
    )
    if parts[0] == "initial" and len(parts) == 2:
        out |= {"source": "bfcl", "role": "initial", "case_id": parts[1]}
    elif parts[0] == "toolmisusebench" and len(parts) == 3:
        out |= {"source": "toolmisusebench", "case_id": parts[1], "role": parts[2]}
    elif (
        parts[0] in ("transient", "persistent")
        and parts[1] in ("small", "fallback")
        and len(parts) == 6
    ):
        out |= {
            "source": "bfcl",
            "setting": parts[0],
            "role": parts[1],
            "case_id": parts[2],
            "fault": parts[3],
            "arm": parts[4],
            "variant": parts[5],
        }
    elif parts[0] == "transient" and parts[1] == "replan" and len(parts) == 5:
        # Amendment 11: the fallback re-plans the step from the first-call messages
        out |= {"source": "bfcl", "setting": parts[0], "role": "fallback", "case_id": parts[2],
                "arm": parts[4], "variant": "replan"}
    elif parts[0] in ("transient", "persistent") and parts[1] == "continuation" and len(parts) == 5:
        out |= {
            "source": "bfcl",
            "setting": parts[0],
            "role": "continuation",
            "case_id": parts[2],
            "state": parts[3],
            "step": parts[4],
        }
    else:
        raise ValueError(f"unknown call key shape: {key}")
    return out


def flatten(archive_id, saved, keep_logprobs=False):
    binding, response = saved["binding"], saved["response"]
    choice = response.get("choice") or {}
    record = {"archive": archive_id, "key": binding["key"]} | parse_key(binding["key"])
    record |= {
        "model": binding["model"],
        "messages_sha256": binding["messages_sha256"],
        "messages": saved["messages"],
        "response_text": (choice.get("message") or {}).get("content"),
        "action": response.get("action"),
        "nll": response.get("nll"),
        "seconds": response.get("seconds"),
        "usage": response.get("usage"),
        "token_evidence": saved.get("token_evidence"),
    }
    if keep_logprobs:
        record["logprobs"] = choice.get("logprobs")
    return record


def records(path, archive_id=None, verify=True, keep_logprobs=False):
    """Yield one flat record per saved call (calls/*.json), in key order.

    Archives that carry a .sha256 sidecar per record have each record checked; an archive
    written before per-record sidecars existed (the original study) is checked as a whole
    against its committed archive sidecar instead."""
    path = Path(path)
    archive_id = archive_id or path.stem
    with zipfile.ZipFile(path) as archive:
        members = set(archive.namelist())
        names = sorted(n for n in members if n.startswith("calls/") and n.endswith(".json"))
        per_record = any(n + ".sha256" in members for n in names)
        if verify and not per_record:
            sidecar = path.with_suffix(path.suffix + ".sha256")
            expected = f"{sha256(path.read_bytes())}  {path.name}\n"
            if not sidecar.is_file() or sidecar.read_text(encoding="utf-8") != expected:
                raise ValueError(
                    f"{path.name}: no per-record sidecars and no matching archive sidecar"
                )
        for name in names:
            data = archive.read(name)
            if verify and per_record:
                expected = f"{sha256(data)}  {Path(name).name}\n".encode()
                if archive.read(name + ".sha256") != expected:
                    raise ValueError(f"{path.name}:{name}: record checksum does not match")
            yield flatten(archive_id, json.loads(data), keep_logprobs)


def export(out_dir, keep_logprobs=False):
    """Write calls-<id>.jsonl per archive (sorted keys, LF), return {id: record count}."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    for archive_id, spec in ARCHIVES.items():
        target = out_dir / f"calls-{archive_id}.jsonl"
        n = 0
        with target.open("w", encoding="utf-8", newline="\n") as handle:
            for record in records(spec["path"], archive_id, keep_logprobs=keep_logprobs):
                handle.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")
                n += 1
        counts[archive_id] = n
    return counts


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    ex = sub.add_parser("export", help="write one JSON Lines file per archive")
    ex.add_argument("--out", type=Path, required=True)
    ex.add_argument("--keep-logprobs", action="store_true")
    args = parser.parse_args()
    for archive_id, n in export(args.out, args.keep_logprobs).items():
        print(f"{archive_id:12s} {n:5d} calls")


if __name__ == "__main__":
    main()
