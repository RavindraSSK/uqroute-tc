from hashlib import sha256
from pathlib import Path

from uqroute_tc.inference.pilot import _atomic_json

EVIDENCE = Path(__file__).resolve().parents[2] / "docs/evidence"


def test_atomic_json_writes_lf_with_a_crlf_platform_default(tmp_path, monkeypatch):
    path_open = Path.open

    def open_with_crlf_default(path, mode="r", *args, **kwargs):
        if mode == "w" and kwargs.get("newline") is None:
            kwargs["newline"] = "\r\n"
        return path_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_with_crlf_default)
    output = tmp_path / "evidence.json"
    _atomic_json(output, {"text": "first\r\nsecond"})
    assert output.read_bytes() == b'{\n  "text": "first\\r\\nsecond"\n}\n'


def test_committed_evidence_sha256_sidecars_match_raw_bytes():
    sidecars = sorted(EVIDENCE.rglob("*.sha256"))
    assert sidecars, "No committed evidence sidecars found."
    for sidecar in sidecars:
        data = sidecar.read_bytes()
        assert b"\r\n" not in data, sidecar.relative_to(EVIDENCE)
        for line in data.decode("utf-8").splitlines():
            expected, filename = line.split(maxsplit=1)
            artifact = sidecar.parent / filename.removeprefix("*")
            assert sha256(artifact.read_bytes()).hexdigest() == expected, sidecar.relative_to(EVIDENCE)
