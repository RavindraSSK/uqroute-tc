# When Does Escalation Rescue a Failed Tool Call?

> **Anonymized review copy.** Author names and account handles were replaced, and every checksum that covered a changed file was recomputed, so `python -m tools.reproduce` verifies this copy. Results are unchanged.

Code, data and preregistration record for *When Does Escalation Rescue a Failed Tool Call? A Preregistered Study of Uncertainty Routing*.

> **Reproduce every number in the paper:** `python -m tools.reproduce` (CPU only, a few minutes). See [`REPRODUCE.md`](REPRODUCE.md).

## The question

After a small model's tool call meets a fault, should its retry go to a larger model? We test a gate that refers the retry when the small model's mean token negative log-likelihood is high, always against **matched random referral** that spends the same budget within each fault type. Cutoffs are fitted on development cases only and frozen with git tags before any held-out request.

## What is here

| Path | Contents |
|---|---|
| `paper/` | LaTeX source; `paper/generated/` is written by `tools/paper/make_assets.py` |
| `docs/evidence/` | Hashed archives of every request, response and token log-probability, plus each analysis's output |
| `docs/evidence/original/` | The earlier Qwen2.5-7B → 14B study's archive |
| `release/` | Datasheet and manifest for the released model calls |
| `tools/analysis_v1/` | Registered and exploratory analyses (each output states which) |
| `tools/bfcl_recovery_v1/` | BFCL multi-turn fault simulator and recovery policies |
| `tools/reproduce.py` | Verifies every checksum and recomputes every analysis |

## Setup

Python 3.10 to 3.13.

```bash
git clone <repository-url>
cd uqroute-tc
python -m venv .venv && source .venv/bin/activate
python -m pip install -e ".[analysis,client,dev]"
python -m tools.reproduce
pytest -q
```

No GPU or API key is needed to reproduce the paper; the GPU runs are replayed from the released archives.

## Scope note

The injected faults are spurious errors that clear on a retry, so the testbed measures whether an agent keeps or restores a correct call after a misleading error. See the paper's Limitations.

Earlier project material (the RobustBench-TC routing study and demo) is described in [`docs/CAPSTONE_README.md`](docs/CAPSTONE_README.md).

## License

To be added.
