# Reproducing the paper's numbers

One command, CPU only, about two minutes. It sends no model request and needs no GPU or account.

```bash
git clone <this repository> uqroute-tc && cd uqroute-tc   # or download the ZIP, unzip it and cd into it
python -m tools.reproduce
```

Requirements: Python 3.10–3.13 and `pip` (used once to download the pinned BFCL wheel from
PyPI). No other package is needed.

## What it does

| Step | Check |
| --- | --- |
| 1 | Every committed evidence file under `docs/evidence/` matches its `.sha256` sidecar. |
| 2 | Downloads `bfcl-eval==2026.3.23` into `inputs/amendment6/` and checks its SHA-256 (`3bb6dfa5…3a0a`). |
| 3 | Recomputes the main held-out table from the committed per-episode rows (`bfcl-rows.json`): fault-macro success of every policy and the registered paired group-bootstrap intervals (2,000 draws, seed 42). Both must equal the committed `bfcl-summary.json`. |
| 4 | Re-runs every secondary, exploratory and post-hoc analysis from the saved calls and requires byte-identical output to the committed evidence: cost and budget curve, token-price sensitivity, N1 error-message ablation, Amendment 7 (72B fallback), signal comparison, per-fault breakdown, rescuability, cross-study headroom (original study and Pairs A, B, C), minimum detectable effect, first-call split, Amendment 9 (changed-call fault) and its retry edits, Amendment 10 (unstated interface change), Amendment 11 (re-planning fallback), AUROC within each fault, N2 risk-controlled cutoff. |
| 5 | Writes the main table to `reproduced/main_table.md` and prints it. |

Exit status 0 means every check above passed. `--skip-wheel` skips the three analyses that need
the BFCL wheel.

## What it does not redo

- **Model requests.** The held-out calls (prompts, responses, token log-probabilities, timings)
  are committed as checksummed zips under `docs/evidence/`. Collecting them again needs the
  pinned vLLM image on an A100-80GB; see `tools/modal_runner/README.md`.
- **ToolMisuseBench re-scoring.** Its frozen evaluation bundle is not redistributed here; its
  committed, checksummed summary is printed as is.

## Preregistration

Every registered decision is a git tag made before the data it governs:
`prereg-amendment-2` … `prereg-amendment-6`, `freeze-cutoff-pair-a`, `freeze-cutoff-pair-b`,
`prereg-n1`, `freeze-cutoff-n1`, `plan-cost-analysis`, `prereg-amendment-7`. Results are tagged
`results-heldout-v1`, `results-n1-v1` and `results-amendment-7`. Analyses marked exploratory or post-hoc were written after the held-out
results were known and say so in their output.

## Anonymous mirror (authors only)

1. Put the identity terms, one per line, in `.anon-terms` (ignored by git, never committed).
2. Run `python -m tools.anonymity_check` to list every tracked file that contains them.
3. Create the anonymous mirror from the same commit with the same terms.
4. In the mirror, run `python -m tools.reproduce --anonymized-mirror`: a few evidence files that
   the reproduction does not read contain identity terms, and the mirror's rewriting changes
   their checksums. Every file the reproduction reads is still checked strictly.

## Data release

Every saved model call (10,096 records, 7,764 unique, including the original study's archive) is described in
[`release/DATASHEET.md`](release/DATASHEET.md) and listed with checksums in
[`release/manifest.json`](release/manifest.json). `python -m tools.release.build --check`
re-verifies every record and fails if the manifest is stale; `--bundle dist` writes a
byte-stable `uqroute-tc-calls-v1.tar.gz` (archives, scored files, JSON Lines export, loader).
