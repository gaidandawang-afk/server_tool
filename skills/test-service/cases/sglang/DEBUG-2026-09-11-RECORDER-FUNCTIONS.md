# Recorder functionality verification

## Scope and source

User requested actual tests of recorder consumers: EPLB, load metrics/logs,
and manual start/stop/dump. No product code was changed in this session.

Source: `codex/debug/ft-nohca-static-observe`,
`340fc981c2486cbbfcde639810c101484e902ccd`, derived from the feature branch
`codex/dev/ft-nohca` with the existing keep-recorder fix, post-MLP fault check,
and diagnostic instrumentation. This is not a claim that the feature branch
already contains the keep-recorder fix.

Profile: `ft-nohca-static-debug`; four H20 GPUs 1,2,3,5; ports 6260-6269;
Qwen3-30B-A3B-FP8, DeepGEMM, 128 redundant experts, memory fraction 0.55,
static dispatch and full decode CUDA Graph. The profile uses the diagnostic
Mooncake 0.3.12.post1 wheel at the pg-trace-r1 verify-target, SHA-256
`7bf80cf3a545339f824cf103838a966ca06fd807b8855d93215ad44091bb3334`.
Do not label it an uninstrumented upstream wheel.

Exploratory harnesses are under `work/ft-nohca-static-debug/recorder-case`,
`recorder-component`, and `recorder-auto-case`. Exact commands, attachments,
hashes and dependency imports are preserved by server_tool in each run's
invocation and provenance. Artifacts are under
`work/ft-nohca-static-debug/artifacts/<run>/output/`.

## Exact CUDA component test: recorder-component-r1

PASS: ten behavioral assertions using production recorder, gatherer and
accumulator, actual CUDA capture/replay, and a one-rank NCCL group. Configuration
and metadata are explicit fixtures; this does not simulate multi-rank recovery.

Physical IDs `[0,0,1,3,-1,2,3,3]` and mapping `[0,1,0,1]` produce logical
counts `[3,4]`. Eager and captured replay match exactly. Two passes produce
`[6,8]`; dump resets to zero; stopped replay does not accumulate; restart
restores `[3,4]`. Updating the same mapping to `[1,0,1,0]` produces `[4,3]`
without rebuilding the recorder. The counter address stays unchanged.
GPU load aggregation is `[3,4]`, with balancedness approximately 0.875.
Evidence: `component-results.json`, `stdout.log`, `result.json`.

## Manual control tests before any fault

Service tests explicitly enable metrics and report mode `both`, use a 16-step
statistics window and a 128-forward EPLB interval.

### recorder-functions-r1: FAIL, start endpoint timeout

Four-rank baseline inference succeeds and load metrics appear in the server log.
At 08:12:52 UTC only DP0 logs the start/reset operation. The HTTP start request
times out after 120 seconds. No kill or recovery has occurred.

Code inspection: `DataParallelController.send_control_message` selects only
the first leader when `enable_dp_attention_local_control_broadcast` is false;
the scheduler request receiver nevertheless selects local broadcast when FT is
enabled. The sender/receiver choice is inconsistent in this configuration.

### recorder-functions-r2: harness failure after successful start

Adding the existing `--enable-dp-attention-local-control-broadcast` option makes
all four ranks log reset and the start endpoint return HTTP 200 at 08:17:00 UTC.
The harness then incorrectly parses the endpoint's plain-text response as JSON.
This is a test-script error, not a product failure; fixed before r3.

### recorder-functions-r3: FAIL, second dump timeout

With explicit local control broadcast, start, generation and the first dump
succeed. The saved tensor has shape `[16,48,128]`, nonnegative entries, and
total 3840 (10 recorded token positions x 48 layers x top-8).

The second dump request times out after 120 seconds. Still no kill or rejoin.
At 08:19:07 UTC, DP0 waits on `mooncake_pg_4`, op=3, with peers 1/2/3 missing;
DP1/2/3 wait on `mooncake_pg_1`, op=2, with peer 0 missing. All active bits are
one and peer probes report `dead=0`. Scheduler diagnostics label DP0
MLP 4281 `wait_mask` and the others MLP 4281 `begin`.
This proves a collective-progress failure during the manual-control test;
it does not establish which transition caused the mismatch or whether it is
introduced by the recorder-lifetime fix. Do not claim a permanent deadlock.

Evidence: first dump file and `before-recorded-dump-summary.json`,
`stderr.log` for the second request timeout, `node0.log:152`, `node1.log:95`
and equivalent peer logs. Later stop/restart and post-rejoin manual gates were
not reached. All four owned process groups were cleaned.

## Automatic consumers after recovery

`recorder-auto-r1`: PASS, 99/99 assertions, 08:21:25-08:24:38 UTC. This is a
separate static-kill/rejoin test without manual recorder commands. It retains
the graph/precision/status contract and then checks Prometheus balancedness
and drives sixteen ten-token requests to exercise periodic EPLB.

- Initial DP3 killed after baseline completed at 08:22:28; no inflight request.
- Scale-down and post-shrink precision pass at 08:23:37.
- Replacement DP3 captures its graph once; all four routes recover, DP0 and
  DP3 precision pass, survivors retain their original graphs.
- Recovered metrics include positive sample counts (extend 7, decode 52,
  idle 10) and finite sums. DP0's subsequent server log continues to emit
  balancedness and per-pass counts, including after the periodic rebalance.
- At 08:24:25 all four ranks enter `[EPLBManager] rebalance start`; all finish
  at 08:24:27 (approximately 1.55 seconds). This is within the post-recovery
  drive phase, separate from the earlier scale-down rebalance.
- All sixteen routed-DP3 requests return HTTP 200. An additional offline check
  of the final response against the pre-existing rank-3 precision oracle passes;
  see `post-periodic-eplb-precision.json`. This check is separate from the 99
  assertions in the remote result.
- All owned service groups are cleaned. Final remote `/proc` inspection finds
  no recorder-run-owned processes and no listeners on 6260-6269; GPU and other
  compute-process inventory is saved in `work/ft-nohca-static-debug/recorder-final-resources.json`.

## Conclusion and limits

The retained recorder passes exact CUDA counter/controls tests and one complete
fixed-topology recovery with metrics and a subsequent periodic EPLB cycle.
The manual HTTP workflow is not passing: default control routing blocks start,
and explicit local routing exposes a later repeated-dump collective failure.
Both observed HTTP failures occur before fault injection, so they do not prove
a defect in post-capture recorder retention. Full post-rejoin HTTP stop/dump/
restart remains unvalidated. Only the selected `stat`/Mooncake/Qwen configuration
was exercised; do not claim coverage of every recorder mode or backend.

## Follow-up: explicit local-control, no scheduler FT override

At the user's request, source commit
`b69c32005a8c5a6435549a2e8c3a177ac14ebf02` removes only
`or get_parallel().enable_fault_tolerance` from the scheduler's local-control
condition. The existing flag and scale-joiner condition remain. Both common FT
launchers now explicitly pass `--enable-dp-attention-local-control-broadcast`.
The source change is committed on the existing isolated debug branch, not yet
integrated into `codex/dev/ft-nohca`.

`recorder-explicit-local-r1`: PASS, 134/134 assertions. Same full recorder
functionality harness as r3, with the explicit flag and the new source commit.
Before static kill AND after completed rejoin:

| Operation | Exported logical-count total |
| --- | ---: |
| start, generate, dump | 3840 |
| dump again, no intervening generation | 0 |
| stop, generate, dump | 0 |
| restart, generate, dump | 3840 |

All control HTTP calls return 200. Recovery precision/capture/status gates pass;
subsequent sixteen ten-token requests succeed, all four ranks complete periodic
EPLB, and Prometheus balancedness has nonzero samples. Source cleanliness and
all process cleanup assertions pass. Independent final resource inspection finds
no recorder-run-owned processes and no listeners on 6260-6269; saved under
`artifacts/recorder-explicit-local-r1/final-resources.json`.

This closes the previously untested post-rejoin manual workflow for this single
cold run. It does not establish elimination of the earlier repeated-dump race:
with the explicit flag true, the scheduler's effective local-control decision
was already true before removing the redundant FT condition. The old failure
and this passing run must both remain in the evidence set.

### Two additional cold repetitions requested by the user

Both use unchanged source `b69c32005a8c5a6435549a2e8c3a177ac14ebf02`,
the same explicit local-control flag, and the same recorder harness/configuration.
Executed serially with independent artifacts and resource checks.

| Run | Result | Evidence |
| --- | --- | --- |
| `recorder-explicit-local-r2` | FAIL, 41/42 reached assertions | Start and first dump pass (3840 counts). The second dump times out after 120 seconds, before kill/rejoin. At MLP 5493, DP1 is at `begin`, waiting in `mooncake_pg_1` op=2; DP0/2/3 are at `wait_mask`, waiting in `mooncake_pg_4` op=3. All active bits remain one and probes return `dead=0`. |
| `recorder-explicit-local-r3` | PASS, 134/134 | Full static kill/rejoin, all manual recorder checks before and after recovery, four-rank periodic EPLB and metrics pass. Finished 09:04:25 UTC. |

Both runs were cleaned; each `final-resources.json` confirms no owned recorder
processes and no listeners on 6260-6269. The user required both additional runs
to pass: that acceptance condition is **not met**. Across r1-r3 on this exact
source/configuration there are two passes and one failure; this small sample
is not a reliable failure-probability estimate. No further source changes or
unrequested retries were made.

## Historical recovery broadcast restored, two requested repetitions

Source `9543569aba0313efb1da630774ad932627d8ecdf` restores the complete
`9a53ab3d` implementation of `broadcast_global_expert_location_metadata`, keeping
only the current `_for_recovery` function name for existing callers. This restores
the original contiguous assignments, four-device-tensor broadcast order, CPU
mirror assignments and implicit None return. Scale broadcast, recorder retention
and explicit local-control launch arguments are unchanged. Python AST parsing and
`git diff --check` pass; source was committed locally before remote synchronization.

Two serial cold runs use the same full recorder harness:

| Run | Result | Last successful / failed phase |
| --- | --- | --- |
| `recorder-historical-broadcast-r1` | FAIL, 51/52 reached assertions | Initial record/dump, reset dump, stop/generate/dump, restart and generation pass. The dump after restart times out at 120 seconds. DP3 waits at MLP 4717 `begin` / pg_1 op=2; DP0/1/2 wait at `wait_mask` / pg_4 op=3. |
| `recorder-historical-broadcast-r2` | FAIL, 41/42 reached assertions | Start, generation and first dump (3840 counts) pass. The second dump times out at 120 seconds. DP3 waits at MLP 5190 `begin` / pg_1 op=2; DP0/1/2 wait at `wait_mask` / pg_4 op=3. |

Both failures precede kill and rejoin, so neither run exercises the restored
recovery broadcast. No conclusion about that function's runtime recovery behavior
can be drawn from these two attempts. All owned processes were cleaned; separate
`final-resources.json` files confirm no recorder-run processes or listeners on
6260-6269. Source changes remain on the isolated debug branch. Artifacts and
timeouts are retained without replacing earlier runs or automatically retrying.
