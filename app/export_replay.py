"""Export the read-only demo snapshot from the verified BFCL evidence archive."""

import argparse
import gzip
import io
import json
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

APP_DIR = Path(__file__).resolve().parent
EVIDENCE_PATH = APP_DIR.parent / "docs" / "evidence" / "bfcl_evaluation_v1.json"
SNAPSHOT_PATH = APP_DIR / "data" / "bfcl_replay.json.gz"
EPISODE_POLICIES = ("small", "fallback", "gate", "repair", "hybrid")


def outcome(policy):
    return {
        "primary_success": policy["success"],
        "full_conversation_success": policy["full_conversation"],
        "tool_attempts": policy["tool_attempts"],
    }


def project_episode(archive, row, cutoffs):
    case_id, fault, arm = (row[key] for key in ("case_id", "fault", "arm"))
    episode = {key: row[key] for key in ("case_id", "fault", "arm", "exposed", "exposure")}
    episode.update(
        error=row.get("error"),
        retry=None,
        fallback=None,
        frozen_cutoff=None,
        referral=None,
        outcome=None,
        policy_successes=None,
    )
    if not row["exposed"]:
        return episode | {"route": "unexposed"}
    if "terminal" in row:
        return episode | {"route": "terminal", "outcome": row["terminal"]}

    member = f"calls/transient/small/{case_id}/{fault}/{arm}/standard.json"
    retry = json.loads(archive.read(member))["response"]
    fallback_member = f"calls/transient/fallback/{case_id}/{fault}/{arm}/standard.json"
    fallback = json.loads(archive.read(fallback_member))["response"]
    policies = row["policies"]
    referral = row["route"]
    route = "small" if referral == "small" else "fallback"
    cutoff = cutoffs[arm]["gate"]["cutoff"]
    gate = policies["gate"]
    if referral != "mandatory":
        above_cutoff = cutoff is not None and retry["nll"] > cutoff
        if referral != ("optional" if above_cutoff else "small") or retry["action"] is None:
            raise ValueError(f"Saved cutoff or retry mismatch in {member}")
    if gate["model_calls"]["fallback"] != int(route == "fallback"):
        raise ValueError(f"Saved referral and fallback count differ in {member}")

    return episode | {
        "retry": {"action": retry["action"], "mean_token_nll": retry["nll"]},
        "fallback": {
            "content": fallback["choice"]["message"]["content"],
            "action": fallback["action"],
            "outcome": outcome(policies["fallback"]),
        },
        "frozen_cutoff": cutoff,
        "referral": "none" if referral == "small" else referral,
        "route": route,
        "outcome": outcome(gate),
        "policy_successes": {name: policies[name]["success"] for name in EPISODE_POLICIES},
    }


def export(archive_path, output):
    evidence = json.loads(EVIDENCE_PATH.read_bytes())
    archive_bytes = archive_path.read_bytes()
    archive_hash = sha256(archive_bytes).hexdigest()
    if archive_hash != evidence["archive"]["sha256"]:
        raise ValueError("Archive SHA-256 differs from the committed BFCL evidence")

    with ZipFile(io.BytesIO(archive_bytes)) as archive:
        decision = json.loads(archive.read("decision.json"))
        manifest = json.loads(archive.read("manifest.json"))
        summary_hash = sha256(archive.read("transient-summary.json")).hexdigest()
        if (
            decision["decision"] != "evaluation_complete"
            or manifest["split"] != "evaluation"
            or manifest["setting"] != "transient"
            or manifest["project_revision"] != evidence["project_revision"]
            or manifest["case_ids"] != evidence["case_ids"]
            or manifest["cutoffs"] != evidence["cutoffs"]
            or summary_hash != evidence["transient_summary_sha256"]
        ):
            raise ValueError("Archive metadata does not match the verified held-out evaluation")
        rows = archive.read("transient-rows.json")
        episodes = [
            project_episode(archive, row, manifest["cutoffs"]) for row in json.loads(rows)
        ]

    snapshot = {
        "provenance": {
            "project_revision": manifest["project_revision"],
            "archive_sha256": archive_hash,
            "rows_sha256": sha256(rows).hexdigest(),
            "transient_summary_sha256": summary_hash,
        },
        "case_ids": manifest["case_ids"],
        "episodes": episodes,
        "policy_totals": evidence["per_arm_totals"],
    }
    contents = json.dumps(
        snapshot, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", filename="", mtime=0) as stream:
        stream.write(contents)
    payload = buffer.getvalue()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(payload)
    output.with_suffix(output.suffix + ".sha256").write_text(
        f"{sha256(payload).hexdigest()}  {output.name}\n"
        f"{sha256(contents).hexdigest()}  {output.stem}\n",
        encoding="ascii",
        newline="\n",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, default=SNAPSHOT_PATH)
    args = parser.parse_args()
    export(args.archive, args.output)
