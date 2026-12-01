"""Serve a cached replay of the verified BFCL held-out decisions."""

import gzip
import json
from hashlib import sha256
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

APP_DIR = Path(__file__).resolve().parent
DATA_PATH = APP_DIR / "data" / "bfcl_replay.json.gz"
Arm = Literal["original", "structured"]


def load_snapshot(path: Path) -> dict:
    payload = path.read_bytes()
    expected, filename = path.with_suffix(path.suffix + ".sha256").read_text(
        encoding="ascii"
    ).split()
    if filename != path.name or sha256(payload).hexdigest() != expected:
        raise ValueError("BFCL demo snapshot SHA-256 does not match its sidecar")
    return json.loads(gzip.decompress(payload))


snapshot = load_snapshot(DATA_PATH)
episodes = {
    (row["case_id"], row["fault"], row["arm"]): row for row in snapshot["episodes"]
}
faults = list(dict.fromkeys(row["fault"] for row in episodes.values()))
app = FastAPI(title="UQRoute-TC Recovery Replay", docs_url=None, redoc_url=None)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(APP_DIR / "index.html", media_type="text/html")


@app.get("/api/cases")
def list_cases():
    return {
        "case_ids": snapshot["case_ids"],
        "faults": faults,
        "arms": list(snapshot["policy_totals"]),
        "episode_count": len(episodes),
        "provenance": snapshot["provenance"],
    }


@app.get("/api/cases/{case_id}/episodes/{fault}")
def get_episode(case_id: str, fault: str, arm: Arm = "original"):
    episode = episodes.get((case_id, fault, arm))
    if episode is None:
        raise HTTPException(status_code=404, detail="Episode not found")
    return episode


@app.get("/api/policies/{arm}")
def policy_summary(arm: Arm):
    return {"arm": arm, **snapshot["policy_totals"][arm]}
