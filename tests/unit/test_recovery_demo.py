import gzip
import json
from hashlib import sha256
from pathlib import Path

import pytest

EVIDENCE_PATH = Path(__file__).resolve().parents[2] / "docs/evidence/bfcl_evaluation_v1.json"
SCHEMA_DRIFT = "/api/cases/multi_turn_base_1/episodes/schema_drift"


@pytest.fixture(scope="module")
def client():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        yield client


@pytest.fixture(scope="module")
def evidence():
    return json.loads(EVIDENCE_PATH.read_bytes())


def test_page_and_case_catalog(client, evidence):
    from app.main import DATA_PATH

    page = client.get("/")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert "Cached Qwen 7B retry" in page.text
    assert "Cached Qwen 14B fallback" in page.text
    assert "Featured examples" in page.text
    assert "Follow the decision" in page.text
    assert "Play decision" in page.text
    response = client.get("/api/cases")
    assert response.status_code == 200
    catalog = response.json()
    assert catalog["case_ids"] == evidence["case_ids"]
    assert len(catalog["faults"]) == 5
    assert catalog["arms"] == ["original", "structured"]
    assert catalog["episode_count"] == 780
    assert catalog["provenance"]["archive_sha256"] == evidence["archive"]["sha256"]
    assert catalog["provenance"]["transient_summary_sha256"] == (
        evidence["transient_summary_sha256"]
    )
    assert catalog["provenance"]["snapshot_json_sha256"] == sha256(
        gzip.decompress(DATA_PATH.read_bytes())
    ).hexdigest()


def test_episode_replays_optional_and_no_referral(client, evidence):
    original = client.get(SCHEMA_DRIFT)
    structured = client.get(SCHEMA_DRIFT, params={"arm": "structured"})
    assert original.status_code == structured.status_code == 200
    original, structured = original.json(), structured.json()
    assert original["error"]["code"] == "missing_required_arg"
    assert original["retry"]["action"] == {"tool_name": "ls", "args": {"a": False}}
    assert structured["retry"]["action"] == {"tool_name": "ls", "args": {"a": True}}
    for row in (original, structured):
        assert row["frozen_cutoff"] == evidence["cutoffs"][row["arm"]]["gate"]["cutoff"]
        assert row["outcome"]["primary_success"] is True
        assert row["outcome"]["full_conversation_success"] is False
    assert original["retry"]["mean_token_nll"] > original["frozen_cutoff"]
    assert (original["referral"], original["route"]) == ("optional", "fallback")
    assert structured["retry"]["mean_token_nll"] < structured["frozen_cutoff"]
    assert (structured["referral"], structured["route"]) == ("none", "small")
    assert original["fallback"]["action"] == {"tool_name": "ls", "args": {"a": False}}
    assert '"ls"' in original["fallback"]["content"]
    assert original["fallback"]["outcome"] == original["outcome"]
    assert original["policy_successes"] == dict.fromkeys(
        ("small", "fallback", "gate", "repair", "hybrid"), True
    )
    assert structured["fallback"] is not None


def test_episode_replays_mandatory_referral(client):
    response = client.get("/api/cases/multi_turn_base_104/episodes/rate_limit?arm=structured")
    assert response.status_code == 200
    episode = response.json()
    assert episode["retry"]["action"] is None
    assert episode["retry"]["mean_token_nll"] is not None
    assert episode["referral"] == "mandatory"
    assert episode["route"] == "fallback"
    assert episode["outcome"]["primary_success"] is False


@pytest.mark.parametrize(
    ("case_id", "fault", "referral", "route", "small", "fallback"),
    [
        ("multi_turn_base_107", "schema_drift", "optional", "fallback", False, True),
        ("multi_turn_base_100", "adversarial_error", "none", "small", True, False),
    ],
)
def test_featured_episodes(client, case_id, fault, referral, route, small, fallback):
    assert f'data-case-id="{case_id}" data-fault="{fault}"' in client.get("/").text
    response = client.get(f"/api/cases/{case_id}/episodes/{fault}", params={"arm": "original"})
    assert response.status_code == 200
    episode = response.json()
    assert episode["referral"] == referral
    assert episode["route"] == route
    assert episode["policy_successes"]["small"] is small
    assert episode["policy_successes"]["fallback"] is fallback
    assert episode["policy_successes"]["gate"] is True


def test_terminal_and_unexposed_episodes(client):
    terminal = client.get("/api/cases/multi_turn_base_1/episodes/authorization_denial")
    unexposed = client.get("/api/cases/multi_turn_base_24/episodes/schema_drift")
    assert terminal.status_code == unexposed.status_code == 200
    terminal, unexposed = terminal.json(), unexposed.json()
    assert terminal["route"] == "terminal"
    assert terminal["outcome"] == {"recovery_calls": 0, "state_unchanged": True}
    assert unexposed["route"] == "unexposed"
    assert unexposed["exposure"] == "unparsed"
    assert unexposed["outcome"] is None
    for row in (terminal, unexposed):
        assert all(
            row[key] is None
            for key in ("retry", "fallback", "referral", "frozen_cutoff", "policy_successes")
        )


@pytest.mark.parametrize("arm", ("original", "structured"))
def test_policy_totals_match_the_evidence(client, evidence, arm):
    response = client.get(f"/api/policies/{arm}")
    assert response.status_code == 200
    assert response.json() == {"arm": arm, **evidence["per_arm_totals"][arm]}

    from app.main import episodes

    arm_rows = [row for row in episodes.values() if row["arm"] == arm]
    recoverable = [row for row in arm_rows if row["route"] in ("small", "fallback")]
    assert sum(row["route"] == "terminal" for row in arm_rows) == 76
    assert sum(row["route"] == "unexposed" for row in arm_rows) == 10
    gate = response.json()["policies"]["gate"]
    assert len(recoverable) == response.json()["exposed"]
    for name in ("small", "fallback", "gate", "repair", "hybrid"):
        totals = response.json()["policies"][name]
        assert sum(row["policy_successes"][name] for row in recoverable) == (
            totals["primary_successes"]
        )
    for row in recoverable:
        assert row["fallback"]["outcome"]["primary_success"] == row["policy_successes"]["fallback"]
        assert row["outcome"]["primary_success"] == row["policy_successes"]["gate"]
    assert sum(row["outcome"]["full_conversation_success"] for row in recoverable) == (
        gate["full_conversation_successes"]
    )
    assert sum(row["route"] == "fallback" for row in recoverable) == gate["fallback_calls"]


def test_invalid_episode_and_arm(client):
    assert client.get("/api/cases/unknown/episodes/schema_drift").status_code == 404
    assert client.get("/api/cases/multi_turn_base_1/episodes/unknown").status_code == 404
    assert client.get(SCHEMA_DRIFT, params={"arm": "unknown"}).status_code == 422


def test_try_weather_sample_and_simulated_error(client, monkeypatch):
    from app import weather

    def unexpected_request(*args, **kwargs):
        pytest.fail("Sample mode should never make an outbound request")

    monkeypatch.setattr(weather, "request_json", unexpected_request)
    assert "Try a question" in client.get("/").text
    assert "Simulate a tool error" in client.get("/try").text
    question = {"question": "What’s the weather tomorrow in St. Louis?"}
    for simulate_fault in (False, True):
        response = client.post("/api/try", json={**question, "simulate_fault": simulate_fault})
        assert response.status_code == 200
        result = response.json()
        assert result["mode"] == "sample"
        assert "Fictional data" in result["answer"]
        assert result["error"] is None
        titles = [step["title"] for step in result["steps"]]
        assert ("Recovery gate" in titles) is simulate_fault
        assert ("14B replacement" in titles) is simulate_fault
    assert client.post("/api/try", json={"question": "Weather tomorrow in Seattle"}).status_code == 422
    assert client.post("/api/try", json={"question": "Will it rain tomorrow?"}).status_code == 200


def test_live_weather_requires_configuration(client, monkeypatch):
    monkeypatch.delenv("UQROUTE_WEATHER_7B_URL", raising=False)
    assert client.get("/api/try").json() == {"live_configured": False}
    response = client.post("/api/try", json={"question": "Weather tomorrow", "mode": "live"})
    assert response.status_code == 503


@pytest.mark.parametrize("retry_score", [0.01, 0.03, None])
def test_live_weather_routes_using_retry_score(client, monkeypatch, retry_score):
    from app import weather

    small_url = "http://small.test/v1/chat/completions"
    fallback_url = "http://fallback.test/v1/chat/completions"
    monkeypatch.setenv("UQROUTE_WEATHER_7B_URL", small_url)
    monkeypatch.setenv("UQROUTE_WEATHER_14B_URL", fallback_url)
    monkeypatch.setenv("UQROUTE_WEATHER_CUTOFF", "0.02")
    requests = []
    action = '{"tool":"get_forecast","day":"tomorrow"}'

    def fake_request(url, *, payload, timeout):
        requests.append((url, payload))
        if payload["logprobs"] and retry_score is not None:
            logprobs = {"content": [{"token": action, "logprob": -retry_score}]}
        else:
            logprobs = None
        return {"choices": [{"message": {"content": action}, "logprobs": logprobs}]}

    def fake_forecast(call):
        assert call.day == "tomorrow"
        return "Mocked National Weather Service result"

    monkeypatch.setattr(weather, "request_json", fake_request)
    monkeypatch.setattr(weather, "forecast", fake_forecast)
    assert client.get("/api/try").json() == {"live_configured": True}
    response = client.post("/api/try", json={
        "question": "Weather tomorrow", "mode": "live", "simulate_fault": True,
    })
    assert response.status_code == 200
    result = response.json()
    assert result["answer"] == "Mocked National Weather Service result"
    used_fallback = retry_score is None or retry_score > .02
    expected = [small_url, small_url] + ([fallback_url] if used_fallback else [])
    assert [url for url, _ in requests] == expected
    assert requests[1][1]["logprobs"] is True
    assert "Simulated tool timeout" in requests[1][1]["messages"][-1]["content"]
    assert client.get("/api/policies/unknown").status_code == 422


def test_snapshot_rejects_a_changed_payload(tmp_path):
    pytest.importorskip("fastapi")
    from app.main import DATA_PATH, load_snapshot

    copy = tmp_path / DATA_PATH.name
    sidecar = DATA_PATH.with_suffix(".gz.sha256")
    (tmp_path / sidecar.name).write_bytes(sidecar.read_bytes())
    payload = DATA_PATH.read_bytes()
    copy.write_bytes(payload)
    assert len(load_snapshot(copy)["episodes"]) == 780
    copy.write_bytes(payload + b"0")
    with pytest.raises(ValueError, match="snapshot SHA-256"):
        load_snapshot(copy)


def test_json_checksum_survives_recompression_and_detects_changed_content(tmp_path):
    pytest.importorskip("fastapi")
    from app.main import DATA_PATH, load_snapshot

    copy = tmp_path / DATA_PATH.name
    sidecar = copy.with_suffix(".gz.sha256")
    contents = gzip.decompress(DATA_PATH.read_bytes())
    json_digest = sha256(contents).hexdigest()
    recompressed = gzip.compress(contents, compresslevel=1, mtime=1)
    assert recompressed != DATA_PATH.read_bytes()
    copy.write_bytes(recompressed)
    sidecar.write_text(
        f"{sha256(recompressed).hexdigest()}  {copy.name}\n{json_digest}  {copy.stem}\n",
        encoding="ascii",
    )
    assert load_snapshot(copy)["provenance"]["snapshot_json_sha256"] == json_digest

    edited = gzip.compress(contents + b" ")
    copy.write_bytes(edited)
    sidecar.write_text(
        f"{sha256(edited).hexdigest()}  {copy.name}\n{json_digest}  {copy.stem}\n",
        encoding="ascii",
    )
    with pytest.raises(ValueError, match="snapshot JSON SHA-256"):
        load_snapshot(copy)
