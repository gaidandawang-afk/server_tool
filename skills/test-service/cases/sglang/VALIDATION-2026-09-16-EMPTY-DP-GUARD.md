# Empty DPC route guard: concurrent request verification

## Scope and commits

- Baseline SGLang `codex/dev/ft-nohca`: `c376a181992426f915a2a08bfc7509e458df5119`.
- Local-control-off parent: `2e1e6ad9b91a0ed477879fa83430629236593eaa`.
- Tested source `codex/debug/ft-empty-dp-guard`:
  `cc0a5459fae831fc800c8d5276232cc8c8d9e9a3`.
- Test contract committed in server_tool `a755df6`:
  `sglang/fault-empty-dp-dispatch-guard`.
- Profile: `profiles/ft-empty-dp-guard.local.env` (ignored local configuration).
- TP=DP=EP=4, GPUs 1,2,3,5; local_ctrl=False, pause strategy,
  Qwen3-30B-A3B-FP8, mem_fraction_static=0.55, max_total_tokens=4096.

The diagnostic source injects all-false/all-true status through
`update_active_ranks` immediately before the existing conditional, selected by
an explicit task-local file. It logs entry state and dispatch by request ID.
The production conditional, `_reject_req`, AbortReq handling and HTTP response
path are unchanged. All schedulers and Tokenizer admission remain healthy.
This proves the conditional's behavior when DPC routes are empty. It does not
prove that any particular natural fault reaches this state or this guard.

## Executed commands and results

```powershell
python tools/server_tool.py --profile profiles/ft-empty-dp-guard.local.env check
python skills/test-service/scripts/run-case.py --profile profiles/ft-empty-dp-guard.local.env --case sglang/fault-empty-dp-dispatch-guard --name empty-dp-guard-r1 --timeout 900 --allow-busy-gpus
python tools/server_tool.py --profile profiles/ft-empty-dp-guard.local.env check
python skills/test-service/scripts/run-case.py --profile profiles/ft-empty-dp-guard.local.env --case sglang/fault-empty-dp-dispatch-guard --name empty-dp-guard-r2 --timeout 900 --allow-busy-gpus
```

`empty-dp-guard-r1`: failed during initialization, before HTTP requests.
At preflight each selected GPU had 70710 MiB free. During weight loading, GPU5
gained external PID 2867472 using 29536 MiB; the KV budget check failed with
`Loaded weights leave no GPU memory ... mem-fraction-static=0.55`, minimum
suggested 0.657. The owned process group was cleaned. This is not guard evidence.

`empty-dp-guard-r2`: **25/25 assertions passed**, exit 0, 09:08:16–09:10:03 UTC.
Source and parameters unchanged. Fresh preflight showed 70710 MiB free on
GPUs1/2/3 and 41167 MiB on GPU5. All original PIDs and the new external PID were
preserved. Startup recomputed memory availability with the new occupancy.

| Observation | Round 1 | Round 2 |
|---|---:|---:|
| Independent un-routed HTTP requests | 32 | 32 |
| Peak client requests in flight | 32 | 32 |
| DPC entry with active=[] and ft=True | 32 | 32 |
| Exact no-active-DP rejection | 32 | 32 |
| Dispatch calls for these RIDs | 0 | 0 |
| Returned abort, zero output tokens | 32 | 32 |
| Request duration range | 0.473–0.657 s | 0.415–0.723 s |

Every response was **HTTP 200**, with empty text/output_ids and
`meta_info.finish_reason={"type":"abort","message":"no active DP rank"}`.
This guard prevents dispatch, but its current AbortReq carries no HTTP error
status, so clients checking only status==200 may mistake the result for success.
No change to this response contract was made.

Initial generation and both post-restoration generations matched the registered
DP0 ten-token oracle. Final FT status was four healthy engines; all four
schedulers remained alive until owned cleanup. Cleanup and source cleanliness
assertions passed. No extra cold run was needed after these checks passed.

## Retrievable evidence

- Local artifacts: `work/ft-empty-dp-guard/artifacts/empty-dp-guard-r{1,2}/`.
- Remote: `/data2/iws/tasks/ft-empty-dp-guard/runs/empty-dp-guard-r{1,2}/`.
- Each output contains server.log, assertions.jsonl, package identity evidence,
  initial/final status and precision records. Successful output additionally
  contains `empty-{1,2}-{00..31}.json` with each request, body, HTTP code and
  timing, and `burst-{1,2}.json` summaries.
- Local resource records: `work/ft-empty-dp-guard/preflight.txt`,
  `preflight-r2.json`, `processes-r2.txt`, `final-resources.json`.
- Generic runner provenance retains exact source commit, script checksums,
  container identity, run status and selected GPU/process snapshots.

No debug-experience-pool update was made.
