"""Re-score a downloaded held-out run on CPU from its saved calls; fails if any output differs."""

import argparse
import json
from pathlib import Path
from time import monotonic

from tools.bfcl_recovery_v1 import run

from .eval_collection import collect_evaluation
from .eval_plan import load_eval_pair


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", choices=("A", "B", "C"), required=True)
    parser.add_argument("--input", type=Path, required=True, help="Downloaded outputs/amendment6/eval/<pair>")
    parser.add_argument("--inputs", type=Path, default=run.ROOT / "inputs/amendment6",
                        help="Staged wheel, ToolMisuseBench bundle and toolmisusebench-data/")
    args = parser.parse_args()
    if args.pair == "C":
        from .pair_c import load_c_plan
        plan, seed = load_c_plan(), args.input  # Amendment 7: every request is already saved.
    else:
        plan, seed = load_eval_pair(args.pair), None
    saved = run.read(args.input / "manifest.json")
    result = collect_evaluation(
        plan, args.inputs, args.input, image=saved["image"], revision=saved["project_revision"],
        commit=lambda: None, verify_weights=lambda model: None, started=monotonic(),
        freeze_commit=saved["freeze_commit"], replay=True, seed_source=seed,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
