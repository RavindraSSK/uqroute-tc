"""Build the data release: a manifest of every saved-call archive, and optionally a bundle.

    python -m tools.release.build                    # (re)write release/manifest.json
    python -m tools.release.build --check            # fail if release/manifest.json is stale
    python -m tools.release.build --bundle dist      # also write dist/uqroute-tc-calls-v1.tar.gz

The manifest lists, per archive: its committed SHA-256 (the sidecar must match), size, split,
study, models, the registration tag it ran under, the episode-level files that score it, and
record counts by source, setting, role and model. Every record's own checksum is verified while
counting. The bundle (for an archive host such as Zenodo or Hugging Face, or an anonymous mirror)
holds the archives, their scored rows and summaries, the datasheet, the manifest, this loader and
the JSON Lines export; it is deterministic (sorted members, fixed times and owners) and is never
committed (dist/ is ignored).
"""

import argparse
import gzip
import io
import json
import tarfile
import tempfile
from collections import Counter
from pathlib import Path

from tools.release.calls import ARCHIVES, EVIDENCE, ROOT, export, records, sha256

RELEASE = ROOT / "release"
MANIFEST = RELEASE / "manifest.json"
NAME = "uqroute-tc-calls-v1"
EPOCH = 1796947200  # 2026-12-11T00:00:00Z: fixed member time, so the bundle is byte-stable
LICENSES = {
    "code": "see the repository's LICENSE (to be chosen by the authors before release)",
    "bfcl_prompts": "Berkeley Function Calling Leaderboard multi-turn data, Apache-2.0",
    "toolmisusebench_prompts": "ToolMisuseBench (Baral and Sigdel, 2026), CC BY 4.0",
    "model_outputs": {
        "Qwen/Qwen3-8B": "Apache-2.0",
        "Qwen/Qwen3-32B-AWQ": "Apache-2.0",
        "Qwen/Qwen2.5-72B-Instruct-AWQ": "Qwen License",
        "meta-llama/Llama-3.1-8B-Instruct": "Llama 3.1 Community License",
        "google/gemma-3-27b-it": "Gemma Terms of Use",
    },
}


def committed_sha256(path):
    sidecar = path.with_suffix(path.suffix + ".sha256")
    digest = sha256(path.read_bytes())
    if sidecar.read_text(encoding="utf-8") != f"{digest}  {path.name}\n":
        raise ValueError(f"{path.relative_to(ROOT)}: sidecar does not match the file")
    return digest


def scored_files(folder):
    """Episode-level outcomes and summaries that sit next to an archive (committed, checksummed)."""
    names = (
        "bfcl-rows.json",
        "bfcl-summary.json",
        "transient-rows.json",
        "persistent-rows.json",
        "toolmisusebench-records.json",
        "toolmisusebench-summary.json",
        "run-summary.json",
        "manifest.json",
    )
    out = {}
    for name in names:
        path = folder / name
        if path.is_file():
            out[path.relative_to(EVIDENCE).as_posix()] = committed_sha256(path)
    return out


def archive_entry(archive_id, spec):
    path = spec["path"]
    counts = Counter()
    for r in records(path, archive_id):
        counts["|".join(str(r[k]) for k in ("source", "setting", "role", "model"))] += 1
    unknown = {k.split("|")[3] for k in counts} - set(spec["models"])
    if unknown:
        raise ValueError(f"{archive_id}: models {sorted(unknown)} are not the registered pair")
    return {
        "path": path.relative_to(ROOT).as_posix(),
        "sha256": committed_sha256(path),
        "bytes": path.stat().st_size,
        "split": spec["split"],
        "study": spec["study"],
        "models": spec["models"],
        "registration_tag": spec["tag"],
        "calls": sum(counts.values()),
        "calls_by_source_setting_role_model": dict(sorted(counts.items())),
        "scored_files": scored_files(path.parent),
    }


def unique_calls():
    """Calls shared by archives (registered reuse, e.g. Pair C seeded from Pair A) count once."""
    seen = {}
    for archive_id, spec in ARCHIVES.items():
        for r in records(spec["path"], archive_id):
            seen.setdefault((r["model"], r["messages_sha256"], r["key"]), []).append(archive_id)
    by_model = Counter(model for model, _, _ in seen)
    shared = Counter("+".join(a) for a in seen.values() if len(a) > 1)
    return {
        "total": len(seen),
        "by_model": dict(sorted(by_model.items())),
        "shared": dict(sorted(shared.items())),
    }


def manifest():
    archives = {i: archive_entry(i, s) for i, s in ARCHIVES.items()}
    return {
        "name": NAME,
        "description": (
            "Every model call of the UQRoute-TC preregistered BFCL multi-turn post-fault "
            "recovery study (Pairs A, B, C and the N1 ablation), with prompts, responses, parsed "
            "tool calls, token log probabilities and mean token NLL, plus the scored episode "
            "outcomes."
        ),
        "datasheet": "release/DATASHEET.md",
        "loader": "tools/release/calls.py",
        "record_checksums": "each calls/<key>.json in an archive has a calls/<key>.json.sha256",
        "total_calls": sum(a["calls"] for a in archives.values()),
        "unique_calls": unique_calls(),
        "licenses": LICENSES,
        "archives": archives,
    }


def render(value):
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def add_bytes(tar, name, data):
    info = tarfile.TarInfo(f"{NAME}/{name}")
    info.size, info.mtime, info.mode = len(data), EPOCH, 0o644
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    tar.addfile(info, io.BytesIO(data))


def bundle(out_dir, value):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    members = {
        "manifest.json": render(value).encode(),
        "DATASHEET.md": (RELEASE / "DATASHEET.md").read_bytes(),
        "tools/release/calls.py": (ROOT / "tools/release/calls.py").read_bytes(),
    }
    for entry in value["archives"].values():
        members[entry["path"]] = (ROOT / entry["path"]).read_bytes()
        for rel in entry["scored_files"]:
            members[f"docs/evidence/{rel}"] = (EVIDENCE / rel).read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        export(tmp)
        for path in sorted(Path(tmp).glob("*.jsonl")):
            members[f"jsonl/{path.name}"] = path.read_bytes()
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name in sorted(members):
            add_bytes(tar, name, members[name])
    target = out_dir / f"{NAME}.tar.gz"
    with (
        target.open("wb") as handle,
        gzip.GzipFile(filename="", mode="wb", fileobj=handle, mtime=EPOCH) as gz,
    ):
        gz.write(raw.getvalue())
    target.with_suffix(".gz.sha256").write_text(
        f"{sha256(target.read_bytes())}  {target.name}\n", encoding="utf-8", newline="\n"
    )
    return target, len(members)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--check", action="store_true", help="fail if the manifest is stale")
    parser.add_argument("--bundle", type=Path, help="also write the release bundle here")
    args = parser.parse_args()
    value = manifest()
    text = render(value)
    if args.check:
        if MANIFEST.read_text(encoding="utf-8") != text:
            raise SystemExit("release/manifest.json is stale: run python -m tools.release.build")
        print(
            f"manifest current: {value['total_calls']} calls in {len(value['archives'])} archives"
        )
    else:
        RELEASE.mkdir(exist_ok=True)
        MANIFEST.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {MANIFEST.relative_to(ROOT)}: {value['total_calls']} calls")
    if args.bundle:
        target, n = bundle(args.bundle, value)
        print(f"wrote {target} ({n} members, {target.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
