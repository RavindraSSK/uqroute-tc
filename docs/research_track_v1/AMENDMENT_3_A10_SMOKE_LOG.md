# Amendment 3 A10 smoke log

## Attempt 1 · Qwen3-8B

The A10 Job used non-registered 16 GiB memory and 2 CPU overrides to schedule faster.
Model weights downloaded in 59 seconds. Model loading then stalled, and vLLM
reported 1.72 GiB of available RAM. The Job reached the 20-minute startup limit
and failed with `failure_stage: model_load`. The report was retained as evidence
of this off-profile attempt: `docs/evidence/amendment3/` holds the smoke report
(with its SHA-256 sidecar), the vLLM server log and the pip freeze, copied from
the NRP volume before it was deleted on 2026-12-11.

## Attempt 2 · Qwen3-8B — cancelled before scheduling (no GPU assigned after several hours); no smoke result. NRP A10 runs are superseded by Amendment 4.

The planned rerun was configured to use the [registered Job spec](../../infra/nrp/amendment3-small-smoke-job.yaml)
with 32 GiB of memory and 4 CPUs. The Job name and output filename are the only
changes from the registered spec.

No benchmark data was collected.
