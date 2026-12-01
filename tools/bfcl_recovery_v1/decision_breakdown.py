"""Reproduce the BFCL gate decision breakdown from the verified replay snapshot."""

import argparse
import gzip
import json
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "app/data/bfcl_replay.json.gz"
OUTPUT = ROOT / "docs/evidence/bfcl_decision_breakdown_v1.json"
ROUTES = {"mandatory": "mandatory", "optional": "optional", "none": "kept_7b"}
CELLS = {
    (True, True): "both_succeed",
    (False, True): "14b_only",
    (True, False): "7b_only",
    (False, False): "both_fail",
}


def summarize(snapshot_path):
    """Check the decompressed JSON checksum before counting saved policy outcomes."""
    contents = gzip.decompress(snapshot_path.read_bytes())
    digest = sha256(contents).hexdigest()
    sidecar = snapshot_path.with_suffix(snapshot_path.suffix + ".sha256")
    checksums = {
        filename: checksum
        for checksum, filename in (
            line.split(maxsplit=1) for line in sidecar.read_text(encoding="ascii").splitlines()
        )
    }
    if checksums.get(snapshot_path.stem) != digest:
        raise ValueError("Replay JSON SHA-256 does not match the snapshot sidecar")
    snapshot = json.loads(contents)
    arms = {}
    for arm, totals in snapshot["policy_totals"].items():
        cross_tab = {route: dict.fromkeys(CELLS.values(), 0) for route in ROUTES.values()}
        for episode in snapshot["episodes"]:
            if episode["arm"] != arm or not episode["exposed"] or episode["route"] == "terminal":
                continue
            route = ROUTES[episode["referral"]]
            scores = episode["policy_successes"]
            expected_gate = scores["small"] if route == "kept_7b" else scores["fallback"]
            if expected_gate != scores["gate"]:
                raise ValueError(f"Gate outcome disagrees with its route for {episode['case_id']}")
            cross_tab[route][CELLS[scores["small"], scores["fallback"]]] += 1

        referred = (cross_tab["mandatory"], cross_tab["optional"])
        kept = cross_tab["kept_7b"]
        rescues = sum(counts["14b_only"] for counts in referred)
        harms = sum(counts["7b_only"] for counts in referred)
        gain_over_small = rescues - harms
        gain_over_fallback = kept["7b_only"] - kept["14b_only"]
        exposed = sum(sum(counts.values()) for counts in cross_tab.values())
        policies = totals["policies"]
        gate = policies["gate"]
        gate_successes = gate["primary_successes"]
        if (
            exposed != totals["exposed"]
            or sum(sum(counts.values()) for counts in referred) != gate["fallback_calls"]
            or gain_over_small != gate_successes - policies["small"]["primary_successes"]
            or gain_over_fallback != gate_successes - policies["fallback"]["primary_successes"]
        ):
            raise ValueError(f"Decision breakdown disagrees with saved totals for {arm}")
        arms[arm] = {
            "exposed_recoverable_episodes": exposed,
            "cross_tab": cross_tab,
            "gate_vs_7b": {"rescues": rescues, "harms": harms, "net_successes": gain_over_small},
            "gate_vs_always_14b": {
                "avoided_harms": kept["7b_only"],
                "missed_rescues": kept["14b_only"],
                "net_successes": gain_over_fallback,
            },
        }

    provenance = snapshot["provenance"]
    return {
        "source": {
            "snapshot_json_sha256": digest,
            "archive_sha256": provenance["archive_sha256"],
            "transient_rows_sha256": provenance["rows_sha256"],
        },
        "endpoint": "Primary faulted-turn success on exposed recoverable episodes",
        "arms": arms,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=SNAPSHOT)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    contents = json.dumps(summarize(args.snapshot), indent=2) + "\n"
    args.output.write_text(contents, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
