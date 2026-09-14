# Double-rank scale-down timing on c376a18199

## Scope and correction

The functional validation baseline remains SGLang
`c376a181992426f915a2a08bfc7509e458df5119` with Mooncake
`d727290c86e4c821a6fc4c22848ae5c0f269f4f5`. The original 60/90-second
failure is recorded in `VALIDATION-2026-09-14-C376.md`.

Calling timeout the largest difference from historical PASS `ed08120112` was
not justified: both source and launch arguments changed. Source comparison
shows the old request receiver implicitly selected local control broadcast
under FT, while c376 requires the explicit flag now supplied by the launcher.
Thus the effective local-control branch is the same. The new MLP membership
loss check is a substantive behavioral difference. Recovery metadata/recorder
code and diagnostic logging also differ; historical PASS is not a controlled
source comparison.

The old PASS's approximately 54 seconds was apply-to-rebalance-start latency,
not 54 seconds of expert computation. Its command-to-ACK time was 61.182 seconds.

## Runs

All runs below use the unchanged committed
`fault-kill-pause-double-scale-down` contract and the same container, Qwen FP8
model, Mooncake wheel SHA256, kernel, GPU 1/2/3/5 and inference configuration
as the original failure. Each run passed owned-process cleanup and source
cleanliness checks. Control/observation budgets are 120/180 seconds.

| Run | Source | Outcome |
| --- | --- | --- |
| double-budget120-r2-20260914 | c376a18199 | FAIL, 21/23; ACK timeout at 120 seconds, no EPLB start |
| timing-r1-20260914 | f5ac659dd6, instrumentation only over c376 | PASS, 33/33; ACK 60.850 seconds |
| double-budget120-confirm-20260914-01 | c376a18199 without instrumentation | PASS, 33/33; apply-to-status-complete approximately 42 seconds |
| double-budget120-confirm-20260914-02 | c376a18199 without instrumentation | PASS, 33/33; apply-to-status-complete approximately 61 seconds |

The two final exact-baseline confirmations passed consecutively, including both
survivor precision gates. Counting the earlier 120-second failure, this task has
two successes and one failure on the exact baseline at 120/180 seconds. This is
not evidence of a reliability fix or a guarantee of future completion.

The diagnostic branch `codex/debug/ft-c376-double-timing` adds 20 lines and
replaces one loop header in five files solely to log command delivery, scheduler
exception/receive, mask copies, synchronization and EPLB boundaries. It does not
modify control semantics, graph mode, fault ordering, or pass criteria. Changes
were committed before remote execution, checked with AST parsing and
`git diff --check`. It is not an exact-baseline validation run.

## Measured successful diagnostic path

The following durations use monotonic timestamps from one host. DP0 is used
for the stage decomposition; DP3 follows the same path with millisecond skew.

| Stage | Seconds | Evidence |
| --- | ---: | --- |
| Manager dispatch to scheduler handler | 23.507 | Dispatch reached DPC immediately; handler ran only after first PG reconciliation and MLP exception |
| Mask copy and explicit device/CPU `sync_after_failure` | about 0.002 | Both sync calls returned `NoPending`; neither is the 30-second wait |
| EPLB pre-barrier | 30.024 | Barrier attempted dead DP2, reported failure, and waited for a second reconciliation window |
| EPLB including missing-expert weight reload | 7.312 | Qwen lacks `generate_weight_name_filter`, so recovery falls back to full weight reload |
| EPLB post-barrier | 0.003 | Both survivors completed together |
| Dispatch through all ACKs | 60.850 | Manager completion timestamp |

At 02:13:37.062 UTC, failure of DP1 opened the first reconciliation window.
DP2 was killed at 02:13:40 while that window was active. Apply was submitted
at 02:13:43. The first window closed at 02:14:07.068; both surviving schedulers
raised the MLP membership-loss exception and received the queued scale command.

At 02:14:07.075/092, the pre-barrier attempted DP2 and recorded `op 6`
(Barrier) transfer failure. Negative link evidence opened a second window at
02:14:07.092. DP2 heartbeat expiration at 02:14:09.847 did not close that window
early. It expired at 02:14:37.098; EPLB then took approximately 7.3 seconds and
the manager collected all ACKs at 02:14:44.

The 60-second manager budget covers waiting for schedulers and their whole
operation; it is not a fresh EPLB-only budget. This measured successful path
exceeds it by 0.850 seconds. Increasing the timeout accommodates this path,
but does not remove the underlying waits or guarantee completion.

## Why the windows exist and why latency varies

Pinned Mooncake source defines a 10-second collective timeout and a default
fault reconciliation window of three times that value (30 seconds). The
comment explains that timeout-based reporters must have time to contribute.
Negative link evidence opens a window; membership decisions and pending
`syncAfterFailure` replies are deferred until the deadline. An active window
is not extended, but fresh negative evidence after its closure opens another.
The worker waits for auto-sync before marking a failed collective DONE.

SGLang's process-exit status, EP active mask and PG membership are separate
mechanisms. SGLang knowing both ranks are dead does not mean all PG groups have
already incorporated that evidence. The pre-barrier's second DP2 failure and
new window directly demonstrate this gap in the measured run.

In exact-baseline confirmation 01, first PG failure detection happened about
10 seconds after kill, and the single 30-second window closed after both dead
ranks' heartbeat timeouts. Both schedulers paused and entered EPLB at
02:17:13; status completion followed at 02:17:21, about 42 seconds after apply.
No second window was observed. The differing window sequence explains why the
successful paths do not have one fixed latency.

Exact-baseline confirmation 02 independently reproduced the two-window path
without diagnostic logs: apply at 02:18:55, first window closes at
02:19:18.498, second at 02:19:48.521, EPLB takes 7.358/7.440 seconds, and status
completion is observed at 02:19:56. This supports the diagnostic timing without
claiming logging has no effect on the probability of the separate failure.

## Separate unresolved failure

The first 120-second run did not reach EPLB. First-window closure at
01:59:52.712 was followed by a membership-loss exception reported for DP3.
There was no corresponding DP0 exception or rebalance-start log before the
manager's 02:01:28 timeout. This is consistent with asymmetric scheduler
progress, but the non-instrumented run cannot establish DP0's exact blocking
call or prove a complete deadlock cycle. Do not describe this failure as merely
another long weight reload, or report that increasing the timeout fixed it.

## Reproduction and evidence

```powershell
python skills/test-service/scripts/run-case.py --profile profiles/ft-c376-validation.local.env --case sglang/fault-kill-pause-double-scale-down --name double-budget120-r2-20260914 --timeout 900
python skills/test-service/scripts/run-case.py --profile profiles/ft-c376-timing.local.env --case sglang/fault-kill-pause-double-scale-down --name timing-r1-20260914 --timeout 900
python skills/test-service/scripts/run-case.py --profile profiles/ft-c376-validation.local.env --case sglang/fault-kill-pause-double-scale-down --name double-budget120-confirm-20260914 --repeat 2 --timeout 900
```

- [120-second failure, final result](D:/Codex/tools/server_tool/work/ft-c376-validation/artifacts/double-budget120-r2-20260914-final/output/result.json)
- [Diagnostic service log](D:/Codex/tools/server_tool/work/ft-c376-timing/artifacts/timing-r1-20260914/output/server.log)
- [Machine-readable timing extraction](D:/Codex/tools/server_tool/work/ft-c376-timing/timing-analysis.json)
- [Exact-baseline confirmation 01](D:/Codex/tools/server_tool/work/ft-c376-validation/artifacts/double-budget120-confirm-20260914-01/output/result.json)
- [Exact-baseline confirmation 02](D:/Codex/tools/server_tool/work/ft-c376-validation/artifacts/double-budget120-confirm-20260914-02/output/result.json)
- [Pinned Mooncake timeout definitions](D:/Codex/tools/server_tool/work/ft-c376-timing/source-evidence/mooncake_communicator.h)
- [Pinned coordinator source](D:/Codex/tools/server_tool/work/ft-c376-timing/source-evidence/coordinator.cpp)

The early snapshot of the failed 120-second run is retained at its original
artifact path; the `-final` destination contains final state and cleanup.
Remote runs, diagnostic worktree and branch are retained. No product fix,
Mooncake window change, or experience-pool update was made in this investigation.
