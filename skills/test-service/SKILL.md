---
name: test-service
description: Create, update, and execute committed service test contracts from reusable operation units while preserving structured evidence for every outcome.
---

# Test Service

Use this skill to run a committed service test against the branch selected by the task profile.

## Contract

Each test is expressed by:

- `TEST.md`: goal, applicable branch, topology, phases, barriers, signals, pass/fail gates and required artifacts.
- `run.sh`: mechanical setup, launch, requests, fault injection, collection and targeted cleanup.

Stable contracts live under `cases/<component>/<case>/`. Compose them from functions in
`scripts/`; do not copy common curl, status, process or precision logic into every case.

## Rules

1. Locate the exact committed contract under `cases/` and verify that it applies to the selected source branch.
2. Do not replace the requested scenario with a nearby test.
3. Verify source HEAD, shared environment, selected GPU and port range.
4. Parallelize only independent work inside the same phase.
5. Preserve causal barriers between baseline, fault, recovery and validation stages.
6. Save each parallel request's response and error independently before aggregation.
7. Bound every readiness, request and outer test wait.
8. Preserve output and provenance on both success and failure.
9. Require at least one structured assertion; exit zero alone is never a pass.
10. Keep every cold repetition in a distinct run and artifact directory.
11. Read `references/evidence.md` before creating or changing a test contract.

Task-local exploratory tests go under ignored `work/<profile>/<task>/`. Stable behavioral
contracts must be promoted into `cases/`; no committed case may source files from another project.

Run a committed case with `scripts/run-case.py`. Use `tools/server_tool.py` directly only when
the task needs nonstandard committed attachments.

## Independent validation groups

From the repository root, specify one group, profile, committed case and fresh name per job.

```bash
python skills/test-service/scripts/run-case.py --timeout 900 \
  --job A profiles/a.local.env sglang/fault-v1-nixl-middle nixl-1 \
  --job B profiles/b.local.env sglang/fault-v1-moon-tail tail-1 \
  --job B profiles/b.local.env sglang/fault-v1-moon-middle middle-1
```

A and B run concurrently. B runs in order. Within one invocation the runner checks GPU
UUIDs, port ranges in each Linux network namespace and distinct profile roots. It assigns
no resources and takes no cross-invocation locks. Check live usage first. Use one profile
per group when reusing the same resources. Use a separate run name for each execution.
Keep jobs in different phases of a dependent workflow in separate invocations.

A group advances after fetching a terminal result with `control/released`. A failed
assertion still fails the batch but does not prevent safe reuse. Missing cleanup proof,
transport failure or an unreadable result blocks subsequent jobs in that group.
The final JSON lists status and artifact directory per job. Single cases keep
`--profile ... --case ... --name ... [--repeat N]` and stop on first failure.

## FT v1 profiles

See the [SGLang case index](cases/sglang/INDEX.md) for GPU counts and workloads.
Use explicit numeric `GPU_IDS`, an isolated network namespace, at least 12 ports, a
DeepSeek-V2-Lite-Chat BF16 model, compatible Mooncake EP/PG and kernel roots and
`SGLANG_FT_MEM_FRACTION_STATIC`. Set `MIN_FREE_GPU_MEMORY_MIB` above 30720 when
the model needs a higher floor. Existing GPU processes still require approval.
Optional `SGLANG_FT_EXTRA_PYTHONPATH` and `SGLANG_FT_EXTRA_LIBPATH` select additional
dependencies. `SGLANG_FT_MODEL_CACHE` and `SGLANG_FT_PG_CACHE` seed private caches.
NIXL cases target 1.5.0. The BF16 kernel symbol check defaults to `rmsnorm`.
Overlap defaults to enabled in these cases.
Native expansion sets a temporary admin key only for the primary server.

For the v1 greedy probe require [25, 185, 185] and compare aligned finite output
logprobs with the initial baseline, with absolute difference at most 0.05 per token.
Replacement checks cover routing and availability only. Record stream and non-stream
outcomes per request. A short request timeout alone cannot identify the assigned rank.

## Model-specific profile settings

Committed SGLang cases take the model from `MODEL_PATH`. A profile may also select:

- `SGLANG_KERNEL_REQUIRED_SYMBOL` (default `fp8_blockwise_scaled_mm`; main-based
  SGLang with `sglang-kernel==0.4.5` uses `fp8_scaled_mm`);
- `SGLANG_FT_EP_NUM_REDUNDANT_EXPERTS` (default `128`);
- `SGLANG_FT_MEM_FRACTION_STATIC` (default `0.75`);
- `SGLANG_FT_MOE_RUNNER_BACKEND` (default `deep_gemm`);
- `SGLANG_FT_MOONCAKE_TRANSPORT_MODE` (`mixed-nvlink` by default, or
  `tcp-fallback` to force TCP and the Mooncake EP Python fallback);
- `SGLANG_FT_EP_DISPATCH_ALGORITHM` (`dynamic` for ordinary launchers unless
  explicitly selected; rejoin launchers default to `static`);
- `SGLANG_FT_DETERMINISTIC_INFERENCE` (`1` for ordinary FT launchers and `0`
  for native no-FT launchers unless explicitly selected);
- `SGLANG_FT_OVERLAP_SCHEDULE` (`0` by default for ordinary FT launchers; set
  `1` only in contracts that include concurrent requests and explicit overlap
  coverage assertions);
- `SGLANG_FT_RANDOM_SEED` for an optional fixed non-negative seed;
- `SGLANG_FT_CUDA_GRAPH_MODE` (`disabled` by default, or `decode-only` for
  full decode CUDA Graph with prefill graphs disabled in rejoin launchers);
- `SGLANG_DEEPEP_BF16_DISPATCH` (`0` by default; use `1` for a compatible
  DeepSeek BF16/DeepGEMM environment);
- `SGLANG_FT_PRECISION_ORACLE_FAMILY` (default
  `qwen-fp8-d4t4e4-count10-no-overlap`);
- `SGLANG_FT_RELIABLE_ORACLE_ID` for the optional four-token rejoin request.
- `SGLANG_FT_CONTROL_PHASE_TIMEOUT_SEC` (test default `60`) and
  `SGLANG_FT_CONTROL_WAIT_TIMEOUT_SEC` (test default `90`); the observation
  timeout must be greater than the product control-phase timeout.
- `SGLANG_FT_PAUSE_TIMEOUT_SEC` (default `300`; timeout-specific contracts may
  shorten it explicitly).
- `SGLANG_FT_ELASTIC_EP_SCALE_TIMEOUT_SEC` (test default `150`) and
  `SGLANG_FT_ELASTIC_EP_WAIT_TIMEOUT_SEC` (test default `180`) for the separate
  runtime Elastic EP scale/recovery path.
Ordinary fault-scenario gates resolve their oracle as
`<family>-rank<rank>-r<redundant-experts>` and accept only sequences already listed in that
entry's `known_output_ids`. If an entry has no known-sequence list, the gate falls back to
its canonical `output_ids`. A test run must never register its own output as passing.
Strict token equality is reserved for dedicated precision-attribution runs with matched
native no-FT controls. Use a distinct flat profile, task root and artifact root for each
model and configuration.
