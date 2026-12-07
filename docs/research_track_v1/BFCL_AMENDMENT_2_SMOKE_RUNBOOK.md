# Amendment 2 serving smoke tests

Use the profiles and contingency order in [Amendment 2](BFCL_RECOVERY_AMENDMENT_2_NEW_PAIRS.md).
The smoke entry point serves one registered model at a time. It does no
benchmark scoring or cutoff fitting.

1. Install the pinned runtime and run the existing BFCL development CPU
   preflight with the pinned wheel. For gated checkpoints, set `HF_TOKEN` in
   the environment and run `python -m tools.bfcl_recovery_v1.amendment2_smoke
   --model llama8b --access-only`, repeating for the applicable Gemma profile.
2. Export the frozen development prompt catalog from the two verified
   archives. Keep the output outside Git. The exporter reads only the
   development prompt records and emits a SHA-256 sidecar. The ToolMisuseBench
   source archive contains other records that the exporter does not open.

```bash
python -m tools.bfcl_recovery_v1.amendment2_catalog \
  --bfcl-development uqroute_bfcl_development.zip \
  --toolmisusebench-archive uqroute_main_complete_20261130_080544_272702.zip \
  --output development-prompts.json
```

The longest probe is measured over the exported initial and saved recovery
histories. A new model can generate different subsequent histories.

3. Set the remaining Kaggle GPU quota, then run
   the smoke command once per applicable profile. Use a separate output
   path for each profile and preserve failed reports.

```bash
python -m tools.bfcl_recovery_v1.amendment2_smoke \
  --model qwen32b --gpu T4 \
  --development-prompts development-prompts.json \
  --remaining-quota-seconds "$UQROUTE_SMOKE_QUOTA_SECONDS" \
  --runtime-id "$UQROUTE_SMOKE_RUNTIME_ID" \
  --output /kaggle/working/qwen32b-t4-smoke.json
```

On NRP use `--gpu A100` and omit the Kaggle quota. On Kaggle save output
under `/kaggle/working`. The CLI writes an atomic report after each probe,
skips saved probes on resume, and records each attempt's current quota. It
emits a SHA-256 sidecar when the command finishes.

The runner derives planned request counts from the registered arms, frozen
panel sizes, eligible prompt types and model roles. BFCL budgets both
development fault settings and uses the largest observed per-case
continuation count in the exported histories as a planning allowance.
`--registered-requests` is an optional equality assertion. The quota
projection includes the current attempt's elapsed smoke work and startup
overhead per projected 12-hour Kaggle session. Peak memory is sampled.

4. Assemble the preflight manifest using a JSON allocation record with
   `nrp_a100` and `nrp_a100_80gb` booleans,
   `kaggle_remaining_quota_seconds`, and `availability_evidence` describing
   the observed allocation. Pass every completed smoke report with
   `--report`. The CLI applies the registered fallback sequence.

```bash
python -m tools.bfcl_recovery_v1.amendment2_manifest \
  --allocation allocation.json \
  --report qwen8b-t4-smoke.json \
  --report qwen32b-t4-smoke.json
```

Use the default output under `docs/evidence/` only for real smoke records.
Review the per-arm statuses and aggregate Kaggle budget before collection.
