# Current-source overlap/TBO KV cleanup A/B

The historical two-slot leak was **not reproduced** with the current default
cache. Removing the scheduler's committed-length clamp and
`allow_non_spec_overallocated=True` still reclaimed all allocated KV in this
scenario. This is evidence about this configuration, not all cache backends.

## Inputs

- Baseline: `codex/dev/ft-nohca`, `c376a181992426f915a2a08bfc7509e458df5119`.
- Debug branch: `codex/debug/ft-tbo-kv-replay`,
  `bd097702f8dc08917f4667d2caa4bc3379589ed6`.
- Test runner commit: `d1af838`; case `sglang/fault-tbo-kv-ab`.
- Profile: local `profiles/ft-tbo-kv-replay.local.env`.
- GPUs 1,2,3,6; Qwen3-30B-A3B-FP8; TP=DP=EP=4; FT continue;
  overlap and TBO enabled; page size 1; graph disabled.
- Both modes retain pop-after-success. A uses fixed cleanup; B bypasses only
  the scheduler clamp and tail-release permission, using the current release
  function. B is not a full restoration of the historical cache implementation.

Run command (substitute the recorded run name):

```powershell
python skills/test-service/scripts/run-case.py --profile profiles/ft-tbo-kv-replay.local.env --case sglang/fault-tbo-kv-ab --name kv-ab-r2-a --timeout 900 --allow-busy-gpus
```

## Observations

| Run | Result | KV unaccounted after cleanup | Leak log occurrences |
| --- | --- | --- | --- |
| kv-ab-r1-b | Startup failed: auto-selected port 37185 EADDRINUSE | Not measured | Not applicable |
| kv-ab-r2-b | Leak hypothesis rejected; 13/15 assertions | 0 | 0 |
| kv-ab-r2-a | 16/16 assertions, exit 0 | 0 | 0 |

The B run exits 1 because the test expected two leaked slots; the failed
assertions are `kv_ab_leak` and aggregate `case_result`. It is not a service
failure. Its post-fault scheduler-count gate is skipped after that assertion.
The initial four-scheduler gate and owned-process cleanup both pass.

Both behavioral runs observed genuine TBO decode (`bs=2`, split index 1),
then injected a coordinated forward exception. Both real requests had
committed=allocated=14 and actual token count=13. Each received one
SchedulerFault/503 terminal. Cleanup returned both request rows, with unique
free pages and capacity 4096 = free 4076 + evictable 20 + protected 0.
A clamps committed to 13; B leaves it at 14. Both set allocated=0.
Fresh ten-token output exactly matched the pre-fault baseline in each run:
`[3197,279,1372,374,74916,553,220,18,11,3270]`.

## Why the historical outcome differs

Both server logs explicitly report `impl=UnifiedRadixCache`. Current
`UnifiedRadixCache.cache_finished_req` frees the range from protected length
through `kv_len_to_handle` when `is_insert=False`. Therefore B releases the
extra slot even though actual token count is shorter than committed length.

In historical `4af278dd0`, `RadixCache.cache_finished_req` slices the KV row
using `len(token_ids)`, which is bounded by actual input/output tokens.
Without the FT clamp and tail release, this leaves the extra slot outside
both freed ranges. The current Python `RadixCache` still has a similar
token-length slice, but it was not the selected backend in these runs.
No legacy-backend behavioral result is claimed here.

These A/B runs do not prove necessity of `_process_next_overlap_result`:
dequeue order is identical in both modes. They also do not establish that
removing the FT tail handling is safe for other backends or scenarios.

## Evidence

Local artifacts: `work/ft-tbo-kv-replay/artifacts/<run>/output/`.
Remote artifacts: `/data2/iws/tasks/ft-tbo-kv-replay/runs/<run>/output/`.
Each behavioral run includes `summary.json`, `kv-audit.json`, trigger evidence,
both raw SSE streams and parsed responses, baseline/after responses, server
log, assertions, source/dependency provenance, and task cleanup evidence.
The initial import experiment on historical source failed ABI checks and is
not counted as a behavioral result.
