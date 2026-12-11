"""List where identity terms appear in the tracked files, before making an anonymous mirror.

    python -m tools.anonymity_check            # terms from .anon-terms (one per line, untracked)
    python -m tools.anonymity_check --term X   # or give terms directly

The term list is never committed (it would itself identify the authors): .anon-terms is in
.gitignore. Matching is case-insensitive and also looks inside zip members. A hit in a file
that has a .sha256 sidecar is marked, because a mirror that rewrites text breaks that checksum
(run the reproduction there with --anonymized-mirror). Exit status 1 if anything is found.
"""

import argparse
import re
import subprocess
import sys
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TERMS_FILE = ROOT / ".anon-terms"


def tracked():
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True
    ).stdout
    return [ROOT / name for name in out.decode().split("\0") if name]


def load_terms(given, path=TERMS_FILE):
    terms = list(given)
    if not terms and path.is_file():
        terms = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    terms = [t for t in terms if t and not t.startswith("#")]
    if not terms:
        raise SystemExit("No terms: write them one per line in .anon-terms, or pass --term.")
    return terms


def hits(data, pattern):
    return Counter(m.group(0).lower() for m in pattern.finditer(data.decode("utf-8", "ignore")))


def scan(paths, terms):
    pattern = re.compile(
        "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)), re.IGNORECASE
    )
    found = {}
    for path in paths:
        if not path.is_file():
            continue
        counts = Counter()
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as archive:
                for member in archive.namelist():
                    counts += hits(member.encode(), pattern) + hits(archive.read(member), pattern)
        else:
            counts = hits(path.read_bytes(), pattern) + hits(path.name.encode(), pattern)
        if counts:
            found[path] = counts
    return found


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--term", action="append", default=[])
    args = parser.parse_args()
    found = scan(tracked(), load_terms(args.term))
    for path, counts in sorted(found.items()):
        hashed = path.with_suffix(path.suffix + ".sha256").is_file()
        detail = ", ".join(f"{term} ×{n}" for term, n in counts.most_common())
        print(f"{path.relative_to(ROOT).as_posix()}{'  [checksummed]' if hashed else ''}: {detail}")
    print(f"\n{len(found)} files with identity terms")
    sys.exit(1 if found else 0)


if __name__ == "__main__":
    main()
