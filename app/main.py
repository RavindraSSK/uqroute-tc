"""Serve a cached replay of the verified BFCL held-out decisions."""

import gzip
import json
from hashlib import sha256
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from .weather import WeatherQuestion, live_config, run_weather

APP_DIR = Path(__file__).resolve().parent
DATA_PATH = APP_DIR / "data" / "bfcl_replay.json.gz"
Arm = Literal["original", "structured"]


def load_snapshot(path: Path) -> dict:
    payload = path.read_bytes()
    sidecar = path.with_suffix(path.suffix + ".sha256").read_text(
        encoding="ascii"
    )
    checksums = {}
    for line in sidecar.splitlines():
        digest, filename = line.split(maxsplit=1)
        checksums[filename] = digest
    if sha256(payload).hexdigest() != checksums.get(path.name):
        raise ValueError("BFCL demo snapshot SHA-256 does not match its sidecar")
    contents = gzip.decompress(payload)
    json_digest = sha256(contents).hexdigest()
    if json_digest != checksums.get(path.stem):
        raise ValueError("BFCL demo snapshot JSON SHA-256 does not match its sidecar")
    snapshot = json.loads(contents)
    snapshot["provenance"]["snapshot_json_sha256"] = json_digest
    return snapshot


snapshot = load_snapshot(DATA_PATH)
episodes = {
    (row["case_id"], row["fault"], row["arm"]): row for row in snapshot["episodes"]
}
faults = list(dict.fromkeys(row["fault"] for row in episodes.values()))
app = FastAPI(title="UQRoute-TC Recovery Replay", docs_url=None, redoc_url=None)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(APP_DIR / "index.html", media_type="text/html")


@app.get("/try", include_in_schema=False)
def try_page():
    return FileResponse(APP_DIR / "weather.html", media_type="text/html")


@app.get("/api/try")
def try_modes():
    return {"live_configured": live_config() is not None}


@app.post("/api/try")
def try_question(question: WeatherQuestion):
    config = live_config()
    if question.mode == "live" and config is None:
        raise HTTPException(status_code=503, detail="Live weather mode is not configured.")
    return run_weather(question, config)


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
