"""Import a verified checkpoint into an empty Kaggle working directory."""

from __future__ import annotations

import argparse
import tempfile
from collections import Counter
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from tools.development_audits.full_development_scoring_v1.score_full import regular
from tools.held_out_evaluation_v1.execution import load_plan, replay
from tools.held_out_evaluation_v1.score_static import extract_verified, verify_plan_sessions


def restore(archive, root, plan, manifest_sha, *, kaggle_t4_fp16=False):
    manifest, rows, model, generation, protocol = load_plan(plan, manifest_sha)
    model_key = manifest["model_key"]
    stage = manifest["stage"]
    if root.exists() or root.is_symlink():
        raise ValueError("Restore a checkpoint into a new working directory")
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="uqroute-restore-", dir=root.parent) as folder:
        staged = Path(folder) / "checkpoint"
        if archive.is_dir():
            # Kaggle may unpack ZIP uploads and expose the original file tree.
            unpacked = archive
            archive = Path(folder) / "checkpoint.zip"
            with ZipFile(archive, "x", ZIP_DEFLATED) as zipped:
                for path in sorted(unpacked.rglob("*")):
                    if path.is_symlink():
                        raise ValueError("Unexpected symlink in unpacked checkpoint")
                    if path.is_file():
                        zipped.writestr(path.relative_to(unpacked).as_posix(), regular(path))
        files = extract_verified(archive, staged, model_key, stage=stage)
        states = replay(staged / stage / model_key, rows, manifest_sha)
        verify_plan_sessions(
            staged, manifest, manifest_sha, model, generation, protocol, states,
            kaggle_t4_fp16=kaggle_t4_fp16,
        )
        staged.rename(root)
    return {"verified_files": files, "request_counts": dict(Counter(s[0] for s in states.values()))}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archive", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--plan", type=Path, required=True)
    cli.add_argument("--manifest-sha256", required=True)
    cli.add_argument("--kaggle-t4-fp16", action="store_true")
    args = cli.parse_args()
    print(
        restore(
            args.archive, args.output, args.plan, args.manifest_sha256,
            kaggle_t4_fp16=args.kaggle_t4_fp16,
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
