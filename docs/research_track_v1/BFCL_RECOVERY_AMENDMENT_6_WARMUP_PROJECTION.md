# BFCL recovery Amendment 6 · Warmup and quota projection

This amendment was made before any development or held-out collection and
before any benchmark outcome data were available. The decision uses only
serving timings from the [committed Modal smoke reports](../evidence/amendment4/smoke)
and the [existing allocation](../evidence/amendment4/allocation.json).

The prior rule multiplied the slowest wall time across all three probes
by the registered request count, then added startup time separately.
The synthetic probe is the first request after the server reports ready.
It generated only 10–15 tokens per model, yet took 7.7–8.6 seconds. The BFCL
probe uses the longest development prompt. The observed wall times were:

| Model | Synthetic (s) | BFCL (s) | ToolMisuseBench (s) |
| --- | ---: | ---: | ---: |
| Qwen3-8B | 8.11 | 0.91 | 0.44 |
| Qwen3-32B-AWQ | 8.33 | 3.16 | 0.56 |
| Llama-3.1-8B-Instruct | 7.67 | 3.47 | 1.60 |
| Gemma-3-27B-it | 8.61 | 6.14 | 1.25 |

For Amendment 6, multiply the larger of the BFCL and ToolMisuseBench wall
times by the registered request count and add the stored `startup_seconds`
once per active Modal profile. The synthetic probe remains a required
pass/fail check. Its timing includes one-time first-request warmup, which
belongs to startup overhead rather than per-request throughput. The
projection uses the existing startup term for fixed overhead. In the
saved reports, that timer ends at server readiness, so it does not
directly measure the synthetic request. The new estimate still charges
every request at the slower observed benchmark timing.

## Projection and retained arms

Per-model rows use all registered requests before any arm drops. The
aggregate is compared with the same **29,000-second** Modal budget.

| Model | Registered requests | Amendment 4 (s) | Amendment 6 (s) |
| --- | ---: | ---: | ---: |
| Qwen3-8B | 3,782 | 30,846.54 | 3,624.90 |
| Qwen3-32B-AWQ | 2,008 | 16,960.35 | 6,568.05 |
| Llama-3.1-8B-Instruct | 1,770 | 13,716.11 | 6,268.55 |
| Gemma-3-27B-it | 944 | 8,387.89 | 6,059.28 |
| **Aggregate before drops** | **8,504** | **69,910.89** | **22,520.78** |
| **Aggregate after drops** | | **22,624.36** | **22,520.78** |

| Arm | Amendment 4 manifest v1 | Amendment 6 |
| --- | --- | --- |
| `A.BFCL.original` | Kept | Kept |
| `A.BFCL.structured` | Dropped first | Kept |
| `A.ToolMisuseBench.original` | Dropped second | Kept |
| `B.BFCL.original` | Dropped third | Kept |

The [Amendment 4 manifest v1](../evidence/amendment4_preflight_manifest.json)
remains part of the evidence. The
[Amendment 6 manifest](../evidence/amendment6_preflight_manifest.json)
recomputes both projections from the same reports, without rerunning smoke.
The v1 (Amendment 4) manifest was first written on Windows with CRLF (sha256 cc1c97fd0f4afb88b7b675e53f47f359990916d7c13547b75c3b75dcd5b25f97); the committed copy is the same content with LF endings (sha256 b28f83033e1930f3cba3e2cad3d69d276a028ce91e5011a6f0d4ee353d4dc489).
The checked-in sidecar now verifies the LF bytes.

The quota drop order and all other settings remain as registered in
[Amendment 4](BFCL_RECOVERY_AMENDMENT_4_MODAL_A100.md) and
[Amendment 5](BFCL_RECOVERY_AMENDMENT_5_GEMMA_ROLE_MERGE.md), including
hardware, serving profiles, sampling, catalog, model revisions, probe
validity, and evaluation design.
