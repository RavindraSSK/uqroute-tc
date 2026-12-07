# Amendment 2 serving smoke tests

Use the profiles and contingency order in [Amendment 2](BFCL_RECOVERY_AMENDMENT_2_NEW_PAIRS.md).
The smoke entry point serves one registered model at a time. It does no
benchmark scoring or cutoff fitting.

1. Install the pinned runtime and run the existing BFCL development CPU
   preflight with the pinned wheel. For gated checkpoints, set `HF_TOKEN` in
   the environment and run `python -m tools.bfcl_recovery_v1.amendment2_smoke
   --model llama8b --access-only`, repeating for the applicable Gemma profile.
2. Prepare a JSON object with `bfcl` and `toolmisusebench` keys. Each contains
   a list of objects with `case_id`, `prompt_id`, and `messages` (the rendered
   request's chat messages before applying the model template). Supply the
   exact prompt candidates from the frozen development panels, including
   recovery histories where available, with distinct prompt IDs per case.
   Use only development inputs and preserve catalog provenance when
   exporting saved histories. The CLI validates case membership and hashes
   the catalog. It does not generate or validate the provenance of catalog
   text. The longest probe is the longest of the supplied inputs for each
   benchmark under the serving model's tokenizer and chat template.
3. Set the registered request count and remaining Kaggle GPU quota, then run
   the smoke command once per applicable profile. Use a separate output
   path for each profile and preserve failed reports.

```bash
python -m tools.bfcl_recovery_v1.amendment2_smoke \
  --model qwen32b --gpu T4 \
  --development-prompts development-prompts.json \
  --registered-requests "$UQROUTE_SMOKE_REQUEST_COUNT" \
  --remaining-quota-seconds "$UQROUTE_SMOKE_QUOTA_SECONDS" \
  --runtime-id "$UQROUTE_SMOKE_RUNTIME_ID" \
  --output /kaggle/working/qwen32b-t4-smoke.json
```

On NRP use `--gpu A100` and omit the Kaggle quota. On Kaggle save output
under `/kaggle/working`. The CLI writes an atomic report after each probe and
skips saved probes when a matching interrupted attempt resumes. It emits a
SHA-256 sidecar when the command finishes. The quota projection uses startup
time plus the slowest of the three probe request times multiplied by the
planned request count. GPU memory is the maximum observed by the sampler.

The final preflight manifest must record which profiles were selected,
allocation availability, and the aggregate time budget across Kaggle
profiles before benchmark collection starts.
