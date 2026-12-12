"""How each Amendment 9 retry differs from the first call (CPU, exploratory).

Not preregistered; written after the registered Amendment 9 analysis. For every exposed
`interface_change` episode and each model's standard retry, records whether the retry
(a) calls the same tool, (b) uses the renamed argument and drops the old one, and (c) keeps
every other argument exactly as in the first call. Split by first-call correctness (the committed
Pair A repair outcome under a transient rate limit) and by retry success.
"""

import argparse
import json
import zipfile
from collections import Counter
from pathlib import Path

from tools.bfcl_recovery_v1 import run
from tools.bfcl_recovery_v1.simulator import CHANGED
from tools.modal_runner.dev_plan import verified_digest

ROOT = run.ROOT
A = ROOT / "docs/evidence/amendment6/eval/A"
A9 = ROOT / "docs/evidence/amendment9/eval"
OUTPUT = ROOT / "docs/evidence/exploratory/a9_retry_edits.json"


def analyse():
    for path in (A / "bfcl-rows.json", A9 / "transient-rows.json", A9 / "A9-calls.zip"):
        verified_digest(path)
    first = {r["case_id"]: bool(r["policies"]["repair"]["success"])
             for r in run.read(A / "bfcl-rows.json")
             if r["arm"] == "original" and r["fault"] == "rate_limit" and r["exposed"]}
    calls = zipfile.ZipFile(A9 / "A9-calls.zip")
    out = {}
    for role in ("small", "fallback"):
        tally = Counter()
        for row in run.read(A9 / "transient-rows.json"):
            if not row["exposed"]:
                continue
            name = f"calls/transient/{role}/{row['case_id']}/{CHANGED}/original/standard.json"
            action = json.loads(calls.read(name))["response"]["action"]
            initial = row["effective_initial"]
            old = row["error"]["details"]["rejected_argument"]
            new = old + "_v2"
            rest = {k: v for k, v in action["args"].items() if k != new}
            kept = {k: v for k, v in initial["args"].items() if k != old}
            tally["episodes"] += 1
            tally["same_tool"] += action["tool_name"] == initial["tool_name"]
            tally["renamed"] += new in action["args"] and old not in action["args"]
            tally["rest_unchanged"] += action["tool_name"] == initial["tool_name"] and rest == kept
            label = "correct_first" if first[row["case_id"]] else "wrong_first"
            tally[f"{label}.episodes"] += 1
            tally[f"{label}.success"] += bool(row["policies"][role]["success"])
            tally[f"{label}.rest_unchanged"] += rest == kept
        out[role] = dict(sorted(tally.items()))
    return {"status": "exploratory (not preregistered; written after the registered Amendment 9 "
                      "analysis)", "roles": out}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    result = analyse()
    run.write_evidence(args.output, result)
    print(json.dumps(result["roles"], indent=1))


if __name__ == "__main__":
    main()
