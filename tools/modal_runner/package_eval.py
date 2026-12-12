"""Package a downloaded held-out run as committed evidence: outputs, logs and a calls zip.

    python -m tools.modal_runner.package_eval outputs/amendment7/eval/C docs/evidence/amendment7/eval/C C

Checks every SHA-256 sidecar in the run first. The zip has sorted entries and fixed timestamps,
so the same run always gives the same bytes.
"""

import hashlib
import shutil
import sys
import zipfile
from pathlib import Path

OUTPUTS = ("bfcl-rows.json", "bfcl-summary.json", "toolmisusebench-records.json",
           "toolmisusebench-summary.json", "manifest.json", "run-summary.json", "gpu-budget.json",
           "transient-rows.json", "checks.json")  # the last two: Amendment 9


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(source, target, name):
    source, target = Path(source), Path(target)
    sidecars = sorted(source.rglob("*.sha256"))
    for sidecar in sidecars:
        data = sidecar.with_suffix("")
        if sidecar.read_bytes() != f"{sha(data)}  {data.name}\n".encode():
            raise SystemExit(f"Checksum mismatch: {data}")
    calls = sorted(p for p in (source / "calls").rglob("*") if p.is_file())
    target.mkdir(parents=True, exist_ok=True)
    for output in OUTPUTS:
        if (source / output).is_file():
            for file in (output, output + ".sha256"):
                shutil.copyfile(source / file, target / file)
    for log in sorted(source.glob("*.log")):
        shutil.copyfile(log, target / log.name)
    archive = target / f"{name}-calls.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as out:
        for path in calls:
            info = zipfile.ZipInfo(path.relative_to(source).as_posix(), date_time=(2026, 12, 11, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            out.writestr(info, path.read_bytes())
    archive.with_name(archive.name + ".sha256").write_bytes(f"{sha(archive)}  {archive.name}\n".encode())
    print(f"{len(sidecars)} sidecars verified; {len(calls)} call files zipped into {archive}")
    for path in sorted(target.iterdir()):
        print(f"  {path.name}  {path.stat().st_size}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
