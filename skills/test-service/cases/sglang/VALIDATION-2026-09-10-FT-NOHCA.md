# Qwen FT validation on codex/dev/ft-nohca

## Result

2026-09-10 UTC (2026-09-10 to 2026-09-11 Asia/Shanghai): all 16 active scenario
contracts were exercised serially in 19 independent cold runs. No GSM8K was run.
**17 runs passed and 2 failed; 14 of 16 contracts met their acceptance requirements.**
Executed assertions: **767/771 passed**. Each failed run includes one failed
behavioral gate and the final failed case-result gate. Gates after an early failure
were not executed and are not counted as passing.

Continuous Qwen r384 scale-down completed 4->3->2->1 in three independent cold runs,
each passing 45/45 assertions. Exception scale-down passed both non-overlap and overlap,
each 69/69. The two failures are double scale-down and decode CUDA Graph rejoin,
both at the scale-down completion barrier. This is not a full-suite PASS.
All results here are fresh evidence for this source HEAD; historical INDEX results
and the earlier continue/rejoin round were not included.

## Source and configuration

- SGLang: `codex/dev/ft-nohca`, clean commit
  `898e5d677c5aa7a6ebf9071cc1cae35ecb4eb10f` throughout all 19 runs.
- server_tool: `codex/test/ft-pr-ready-nightly`, execution baseline `e03a848`,
  contract preparation `9d42ec37ac3886671c82a5854d56fc73b032057e`.
  Execution-tool and SGLang product code were not modified during this campaign.
- Model: `/data1/models/Qwen3-30B-A3B-FP8`; FP8, DeepGEMM, static EP dispatch,
  deterministic inference and seed 468112651. Native no-FT and CUDA Graph settings
  follow the committed case launchers.
- Explicitly authorized GPU 1,2,3,5. Each run records GPU free memory and existing
  compute processes in `invocation.json`; selected GPUs must have >30 GiB available.
- Kernel 0.4.6.post1 from
  `/data2/iws/deps/sglang-kernel/cu130-cp312-torch2.13.0/0.4.6.post1`,
  required symbol `fp8_scaled_mm`.
- Mooncake 0.3.12.post1, source `d727290c86e4c821a6fc4c22848ae5c0f269f4f5`,
  from `/data2/iws/tasks/mooncake-nightly-cu13-torch213/runs/wheel-r2/output/verify-target`.
  Wheel SHA-256 `2bba26627ee25372d07d6f15bd0f2407df0a6c447ad55bfbb55a828dbf9ac21e`.
- Container `sglang-ssh-nightly-cu13-20260907`, ID
  `0c9ee598961aaaf5e7b536a38e53c9a8c9de4720fd8df3267dbbb05d8924389d`.
  Base image `lmsysorg/sglang:nightly-dev-cu13-20260907-30705c00`;
  derived image digest `sha256:651781610bc684644cb9e7fb234f032b1a5ab934165182cb213525e193507ac6`.

| Profile (ignored local .env) | Redundant experts | Memory fraction | Ports | Variant |
| --- | ---: | ---: | --- | --- |
| `ft-dev-qwen` | 128 | 0.55 | 6260-6269 | ordinary; graph case explicitly enables decode-only |
| `ft-dev-qwen-overlap` | 128 | 0.55 | 6280-6289 | overlap=1 |
| `ft-dev-qwen-r384` | 384 | 0.45 | 6270-6279 | continuous scale-down only |

Each profile owns `/data2/iws/tasks/<profile>`, `/data2/iws/projects/<profile>`
and `D:/Codex/tools/server_tool/work/<profile>/artifacts`. New source directories
were created from the local Git bundle by the standard runner. Local profiles remain
ignored and are not committed. The ordinary r128 profile was not changed.

## Per-round results

Rows are in actual execution order. Artifact links point to the final retrieved result;
its sibling files include assertions, invocation hashes, provenance, logs and responses.

| Round | Case | Profile | Run | Passed assertions | Result |
| ---: | --- | --- | --- | ---: | --- |
| 1 | `fault-exception-continue-discard-resume` | `ft-dev-qwen` | `nohca-20260910-exception-continue-r1` | 25/25 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen/artifacts/nohca-20260910-exception-continue-r1-final/output/result.json) |
| 2 | `fault-exception-pause-retry` | `ft-dev-qwen` | `nohca-20260910-exception-retry-r1` | 34/34 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen/artifacts/nohca-20260910-exception-retry-r1/output/result.json) |
| 3 | `fault-exception-pause-retry-timeout` | `ft-dev-qwen` | `nohca-20260910-exception-timeout-r1` | 24/24 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen/artifacts/nohca-20260910-exception-timeout-r1/output/result.json) |
| 4 | `fault-exception-pause-scale-down` | `ft-dev-qwen` | `nohca-20260910-exception-scale-down-r1` | 69/69 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen/artifacts/nohca-20260910-exception-scale-down-r1-final/output/result.json) |
| 5 | `fault-exception-pause-scale-down` | `ft-dev-qwen-overlap` | `nohca-20260910-exception-scale-down-overlap-r1` | 69/69 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen-overlap/artifacts/nohca-20260910-exception-scale-down-overlap-r1/output/result.json) |
| 6 | `fault-kill-continue-inflight` | `ft-dev-qwen` | `nohca-20260910-continue-inflight-r1` | 22/22 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen/artifacts/nohca-20260910-continue-inflight-r1/output/result.json) |
| 7 | `fault-kill-continue-status-only` | `ft-dev-qwen` | `nohca-20260910-continue-status-r1` | 32/32 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen/artifacts/nohca-20260910-continue-status-r1/output/result.json) |
| 8 | `fault-kill-continue-whole-node-rejoin` | `ft-dev-qwen` | `nohca-20260910-continue-rejoin-r1` | 51/51 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen/artifacts/nohca-20260910-continue-rejoin-r1/output/result.json) |
| 9 | `fault-kill-noft-native-inflight` | `ft-dev-qwen` | `nohca-20260910-noft-inflight-r1` | 21/21 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen/artifacts/nohca-20260910-noft-inflight-r1/output/result.json) |
| 10 | `fault-kill-pause-double-scale-down` | `ft-dev-qwen` | `nohca-20260910-double-scale-down-r1` | 21/23 | [FAIL](D:/Codex/tools/server_tool/work/ft-dev-qwen/artifacts/nohca-20260910-double-scale-down-r1-final/output/result.json) |
| 11 | `fault-kill-pause-scale-down` | `ft-dev-qwen` | `nohca-20260910-scale-down-r1` | 35/35 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen/artifacts/nohca-20260910-scale-down-r1/output/result.json) |
| 12 | `fault-kill-pause-scale-down-then-rejoin` | `ft-dev-qwen` | `nohca-20260910-pause-rejoin-r1` | 63/63 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen/artifacts/nohca-20260910-pause-rejoin-r1/output/result.json) |
| 13 | `fault-kill-pause-scale-down-then-rejoin-cudagraph` | `ft-dev-qwen` | `nohca-20260910-graph-rejoin-r1` | 42/44 | [FAIL](D:/Codex/tools/server_tool/work/ft-dev-qwen/artifacts/nohca-20260910-graph-rejoin-r1-final/output/result.json) |
| 14 | `fault-kill-scale-down-exception-retry` | `ft-dev-qwen` | `nohca-20260910-scale-down-retry-r1` | 47/47 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen/artifacts/nohca-20260910-scale-down-retry-r1/output/result.json) |
| 15 | `fault-rejection-contracts` | `ft-dev-qwen` | `nohca-20260910-rejection-r1` | 45/45 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen/artifacts/nohca-20260910-rejection-r1/output/result.json) |
| 16 | `fault-tpgt1-whole-dp-shutdown` | `ft-dev-qwen` | `nohca-20260910-tpgt1-r1` | 32/32 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen/artifacts/nohca-20260910-tpgt1-r1/output/result.json) |
| 17 | `fault-kill-pause-continuous-scale-down` | `ft-dev-qwen-r384` | `nohca-20260910-continuous-01-r1` | 45/45 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen-r384/artifacts/nohca-20260910-continuous-01-r1/output/result.json) |
| 18 | `fault-kill-pause-continuous-scale-down` | `ft-dev-qwen-r384` | `nohca-20260910-continuous-02-r1` | 45/45 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen-r384/artifacts/nohca-20260910-continuous-02-r1/output/result.json) |
| 19 | `fault-kill-pause-continuous-scale-down` | `ft-dev-qwen-r384` | `nohca-20260910-continuous-03-r1` | 45/45 | [PASS](D:/Codex/tools/server_tool/work/ft-dev-qwen-r384/artifacts/nohca-20260910-continuous-03-r1-final/output/result.json) |

## Failure evidence

### Round 10: double scale-down

`scale_down([1,2])` was accepted at 15:35:22 UTC. The native reconciliation window
expired at 15:36:16, with survivor EPLB beginning then; full weight reload began at
15:36:18. At 15:36:22, `FaultToleranceManager` logged `TimeoutError` from
`_apply_scale_down -> _send_command_collect -> asyncio.wait_for`.
The 90-second test-side completion gate failed with `pending_request_id=None`.
Final status was `healthy,dead,dead,healthy` without a completed request ID.
Matching topology alone does not prove successful apply completion.

Evidence: round 10 `server.log`, `status-scaled-down.json`, `assertions.jsonl` and
`result.json`. Result: 21/23 assertions; post-completion precision gates were not reached.
Cleanup and source-cleanliness assertions passed.

### Round 13: decode CUDA Graph rejoin

Scale-down was accepted at 15:45:13 UTC. At 15:46:13, node0 logged
`FaultToleranceManager` `TimeoutError` while collecting command responses.
The final status was `healthy,healthy,healthy,dead` without a completed request ID;
the same `status_scaled_down_complete` gate failed. Replacement-node startup,
replacement capture and post-rejoin replay/precision gates were not reached.
This must not be reported as a rejoin or graph-replay pass.

Evidence: round 13 `node0.log`, other initial node logs, `status-scaled-down.json`,
`assertions.jsonl` and `result.json`. Result: 42/44 assertions. Every surviving
owned node group was cleaned, and source cleanliness passed.

Both failures show a 60-second control-command timeout and missing completion identity.
This is an observed common symptom, not proof of a shared root cause. No timeout was
increased, assertion relaxed, output oracle changed, or failed run replaced by a retry.
A follow-up debug session should begin with these saved logs and the exact local source.

## Invocation, transport interruptions and final state

Each row used the committed case with one cold run and a unique name:

```powershell
python skills/test-service/scripts/run-case.py --profile profiles/<profile>.local.env --case sglang/<case> --name <run> --timeout 900 --allow-busy-gpus
```

The three continuous repetitions were separate invocations. All causal barriers within
cases remained unchanged. The task-local serial driver and round ledger are under
`work/ft-dev-qwen/ft-nohca-20260910/`; they are ignored, not execution-tool changes.

SSH wait connections were reset with WinError 10054 in rounds 1, 4 and 19. Remote
runs continued independently. Their final state was confirmed and final evidence fetched
to separate `-final` directories; earlier partial downloads were preserved. These were
not new test attempts. Rounds 10 and 13 also have an extra final fetch after the nonzero
case exit. The linked final `result.json`, not the local wait exit code, determines status.
The append-only ledger retains round 4's interim missing-result observation followed by
its final PASS; it is one remote run and is counted once.

All 19 runs have source-cleanliness and owned-process cleanup/exit assertions passing.
Final checks found no selected-port listeners (6260-6289), no selected-GPU compute
processes, and 97853 MiB available on each selected GPU. All three remote source
checkouts still matched the selected clean local HEAD and their profile ownership.
Both local repositories were clean before writing this report.

Remote evidence remains at `/data2/iws/tasks/<profile>/runs/<run>/output/`.
Final resource snapshots and the aggregate result are saved in
`work/ft-dev-qwen/ft-nohca-20260910/summary.json` and `final-processes.txt`.
All source directories, run directories and artifacts were retained.
