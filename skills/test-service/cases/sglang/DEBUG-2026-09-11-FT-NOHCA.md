# FT no-HCA failure investigation, 2026-09-11

This is a diagnostic record, not a replacement for the branch validation report.
The original two failures remain failures unless their original contract is rerun.

The later rejoin mask corruption has now been attributed to a captured expert
recorder use-after-free. See [the dedicated evidence record](DEBUG-2026-09-11-REJOIN-RECORDER-LIFETIME.md).
The unknown-writer statements below are retained as the historical investigation sequence.

Current fix status: the local post-MLP membership-loss pause check is implemented
on the debug branch. The corrected static-kill contract passed two cold runs
(35/35 each), including one with the original Mooncake wheel. The 400-token
CUDA Graph in-flight/rejoin validation is recorded separately below. Historical
"no fix" statements below describe the pre-fix investigation stages.

## Findings

1. **Multi-rank scale-down: the configured control budget is too short for the
   measured Qwen path.** Two native reconciliation windows plus full expert
   reload can take more than 60 seconds. The otherwise unchanged case completed
   in 61.182 seconds with a 120-second control budget and passed both precision
   oracles. A case-specific 120/180 control/wait configuration addresses this
   measured timeout; this is not a promised recovery-time upper bound.
2. **CUDA Graph case's original scale-down failure: SGLang collective-phase
   race during independently delivered control commands.** In `graph-pg-r6`,
   DP0/DP1 processed the control command after MLP iteration 47835; DP2 had
   already entered iteration 47836. The first two waited in the CPU EPLB
   barrier for DP2, while DP2 waited in GPU MLP all-gather for the first two.
   Native logs show identical active masks (ranks 0/1/2 alive, 3 inactive) and
   successful peer-liveness probes. Missing collective participation, not a
   failed transport to a surviving peer, explains this execution.

The second finding establishes the downstream wait cycle, not why self-pause
was missed upstream. The earlier recommendation that a coordinated command
boundary was required was premature. Investigate local PG/EP membership
observation and self-pause first; no rank fault broadcast, centralized pause,
or ready-to-pause consensus is being introduced. Increasing the timeout or
adding another CPU barrier cannot resolve the observed cycle by itself.
No production fix has been applied or claimed. The historical successful
code has the same control-flow structure; this evidence establishes a timing
race, not a regression uniquely introduced by the selected branch.

The separate post-rejoin automatic-EPLB hang seen in the first diagnostic round
remains an additional observation, not an independently proven root cause. It
must be revisited after the original scale-down race is fixed.

## Scope and source

- Original SGLang: `codex/dev/ft-nohca`, `898e5d677c5aa7a6ebf9071cc1cae35ecb4eb10f`.
- Isolated SGLang worktree: `D:/Codex/tools/server_tool/work/ft-nohca-scale-debug/source`.
- Debug branch: `codex/debug/ft-nohca-scale-timeouts`.
- Diagnostic commits: `f603982ce6a88fc57a16de77c49eb9afbbe2bc73` adds command,
  scheduler, mask-copy, EPLB boundary logs and periodic Python stacks;
  `625fd5f28ef735fd0f940a8b681fa163fa6a11d7` adds reset/unequal EP mask logs.
- Mooncake unchanged: `d727290c86e4c821a6fc4c22848ae5c0f269f4f5`, installed wheel
  SHA256 `2bba26627ee25372d07d6f15bd0f2407df0a6c447ad55bfbb55a828dbf9ac21e`.
- Profile: ignored `profiles/ft-nohca-scale-debug.local.env`, Qwen FP8,
  DeepGEMM, redundant experts 128, memory fraction 0.55, GPUs 1/2/3/5,
  ports 6290–6299. Independent remote task and source roots.

Commands use `python skills/test-service/scripts/run-case.py --profile
profiles/ft-nohca-scale-debug.local.env --case sglang/<case> --name <run>
--timeout 900 --allow-busy-gpus`. Local artifacts are under
`work/ft-nohca-scale-debug/artifacts/<run>/output`; remote artifacts are under
`/data2/iws/tasks/ft-nohca-scale-debug/runs/<run>/output`.

## Multi-rank scale-down: reproduced timing boundary

`double-trace-r1`, `fault-kill-pause-double-scale-down`, commit `f603982ce6`:
FAIL, 21/23 assertions. Owned process cleanup and source-clean assertions pass.
UTC timestamps from `server.log` and `stdout.log`:

| Time | Evidence |
| --- | --- |
| 16:29:39 | DP1 killed; PG all-gather detects peer 1 failure, op 3 |
| 16:29:42 | DP2 killed |
| 16:29:45 | FT command dispatched to DP0/DP3 |
| 16:30:09 | First reconciliation expires; both schedulers receive command |
| 16:30:09 | WORLD device/CPU sync return NoPending; pre-EPLB barrier begins |
| 16:30:09 | Barrier detects peer 2 failure, op 6 |
| 16:30:39 | Second reconciliation expires; pre-EPLB barrier completes |
| 16:30:41 | Qwen full weight reload begins on both survivors |
| 16:30:45 | Manager times out at 60.001 seconds, remaining ACKs [0,3] |

This matches the original failure's ~54 seconds before EPLB and full reload
interrupted by the control timeout. It is not a lost API request or a missing
finalization-only defect: command delivery and both scheduler handlers are proven;
the manager's exception path intentionally fail-stops before request completion.
The two native reconciliation windows and Qwen reload exhaust the configured
control budget. A longer-budget diagnostic is needed to distinguish finite slow
completion from a further fault beyond that deadline; it must not erase the
original 60-second failure.

`double-budget120-r2` on `625fd5f28e` changed only the profile's control/wait
budgets to 120/180 seconds. All assertions passed, including both survivor
oracles. However, the command completed in 42.321 seconds: the pre-EPLB barrier
took under a second in this sample. Full reload completed in about seven seconds.
This demonstrates a successful complete same-model path, but does not by itself
prove that extending the timeout fixes the two-window failing execution.

`double-budget120-r3` on sampler-free `ed08120112`, with the same original
Mooncake wheel and 120/180 control/wait budgets, passed all assertions. Two
reconciliation windows expired at 16:58:53 and 16:59:23; the command completed
at 16:59:30 in **61.182 seconds**, followed by both registered survivor oracles.
Together with the original and diagnostic 60-second failures, this confirms
that the Qwen case's 60-second control budget can interrupt an otherwise
successful operation. This is a test/profile budget issue for this measured
path; it does not establish any universal upper bound on recovery time.

## CUDA Graph scale-down/rejoin: distinct observed failure stages

Original validation failed before scale-down completion. In `graph-trace-r1`
on `f603982ce6`, that stage succeeded in 8.549 seconds, including all three ACKs
and the survivor precision assertion. This is a successful stage comparison,
not a successful complete case.

The same run then failed `recovered_dp3` after native recovery and four-healthy
status. At 16:23:59 UTC, replacement DP3 entered automatic EPLB (`force=False`),
both PG sync calls returned NoPending, and its pre-EPLB CPU barrier did not finish.
Repeated stacks show DP3 in `maybe_rebalance_after_rank_fault` → WORLD CPU
barrier, while DP0/DP1/DP2 are in `MLPSyncBatchInfo.all_gather`, line 205
(GPU boolean indexing after submission of the TP device all-gather).
This is an asymmetric collective boundary. The state change that made only DP3
enter EPLB is not yet explained by this first log set. Mask diagnostics were added
before another run. A transient earlier wait at the same all-gather line recovered;
one stack alone is not evidence of permanent deadlock.

`graph-mask-r2` on `625fd5f28e` failed earlier, during scale-down. Final evidence
is in `artifacts/graph-mask-r2-final` (the first local wait lost its SSH connection;
the detached remote run finished and was fetched separately). DPC sent the command
at 16:34:15; DP1 never entered its handler. DP1's scheduler exited with `-11`
(SIGSEGV) at 16:34:36 after remaining in the post-fault MLP all-gather path.
At 16:34:35 the other ranks detected its native communication failure, followed
by another reconciliation window. DP0/DP2 entered the command handler only at
16:35:05; manager timed out at 16:35:15. The later HTTP startup AttributeError
is secondary to the scheduler exit, not the initial trigger.

This initially suggested a runtime/native failure, but the diagnostic sampler
was subsequently implicated (see correction below). Commit
`722be37d2d47f21a80f7f96f4a06d0c1c24081e3` permits debugger attachment only
inside the diagnostic scheduler, for native stack collection in `graph-native-r3`.

### Correction: diagnostic sampler caused a secondary crash

`graph-crash-r4` caught DP0's SIGSEGV in the added periodic traceback thread:
`_Py_DumpTracebackThreads`, not a Mooncake worker. The main thread was in
`msgspec` construction. Other ranks subsequently aborted in the PG worker's
`syncAfterFailure` assertion after the coordinator rank died. Artifacts:
`graph-crash-r4-snapshot/output/native-node*.log`. Consequently, SIGSEGV samples
from the sampler-enabled rounds must not be counted as proof of a product or
Mooncake crash. The original non-instrumented graph failure had no such exit log.
Commit `ed08120112` removes the added periodic sampler; ordinary phase/mask logs
and permission for bounded task-owned debugger inspection remain.

The `graph-native-r3` snapshot also captured PG worker liveness probing inside
`SocketHandShakePlugin::sendProbe` → socket `read`, and another rank waiting in
`AgentHost::syncAfterFailure`. The probe's source configures a 60-second receive
timeout. This is a possible additional wait boundary, not sufficient evidence
of the original root cause, especially given the sampler contamination.

### Sampler-free reproduction and further instrumentation

`graph-phase-r5` on `ed08120112` reproduced the original 42/44 failure without
a SIGSEGV. DP0 and DP1 entered the forced EPLB pre-barrier at 16:51:36. DP2
never entered the command handler. This is **not** evidence that all survivors
entered the same barrier. DP1's native snapshot shows CPU completion waiting;
DP2's PG log remains on the all-gather path (op 3) through the failure interval.
Manager timed out at 16:52:36; cleanup and clean-source assertions passed.

SGLang `a10d740585` adds a scalar MLP sequence/phase counter and a lightweight
stalled-position logger; it does not walk interpreter stacks or read tensors
from the logging thread. This distinguishes a lagging collective from one rank
entering a subsequent collective before the control message reaches it.

Mooncake diagnostic branch `codex/debug/ft-nohca-pg-phase`, isolated worktree
`work/ft-nohca-scale-debug/mooncake-source`, commit
`c9bbcf615a22f3118e78cf3b0b086a5fb96842ec`, adds PG wait group/epoch/slot/signal
and auto-sync logs. No behavior or timeouts changed. The isolated build
`ft-nohca-pg-debug/pg-trace-r1` passed build, import, transport, ELF dependency,
and clean-source checks. Wheel SHA256:
`7bf80cf3a545339f824cf103838a966ca06fd807b8855d93215ad44091bb3334`.
Remote wheel/verification artifacts remain under
`/data2/iws/tasks/ft-nohca-pg-debug/runs/pg-trace-r1/output`; small build evidence
was fetched to `work/ft-nohca-pg-debug/artifacts/pg-trace-r1/output`.
Local pre-commit was unavailable; the affected C++ file compiled in the isolated
build. `graph-pg-r6` uses this wheel and the original 60/90 control/wait budgets.

### Decisive phase evidence: graph-pg-r6

At 17:03:36 UTC, DPC delivered the same scale-down command through independent
rank sockets. `handle_fault_tolerance_command` immediately starts forced EPLB.
`Scheduler.event_loop_normal` processes received requests before calling
`get_next_batch_to_run`; a rank that has not yet received the command can enter
the next MLP collective. The observed positions were:

| Ranks | MLP position | Native collective | Missing participants |
| --- | --- | --- | --- |
| DP0, DP1 | (47835, done) | `mooncake_pg_3`, epoch 3, op 6 (barrier), offset 0 | DP2 signal absent |
| DP2 | (47836, wait_mask) | `mooncake_pg_4`, epoch 3, op 3 (all-gather), offset 1 | DP0 and DP1 signals absent |

The repeated native `active/signal` logs are `0:1/1,1:1/1,2:1/0,3:0/0` on
the barrier participants and `0:1/0,1:1/0,2:1/1,3:0/0` on DP2's all-gather.
Peer probes repeatedly return `dead=0` in hundreds of microseconds. This provides
both sides of the wait cycle, rather than inferring a deadlock from one stack.
The application is sending no more participants to either missing side.

The case's admission-closed/healthy-survivor state is allowed by its contract and
the API accepts the operation. Weakening that assertion or requiring a lucky
message-arrival order would hide the issue. The next investigation must explain
why membership loss did not trigger self-pause before this command arrived.
Any eventual fix needs bounded cold repetitions and the original Mooncake wheel.
All deterministic-output assertions must remain.

`graph-pg-r6` finished FAIL with 42/44 assertions at 17:05:08 UTC. Its complete
artifacts were fetched to `work/ft-nohca-scale-debug/artifacts/graph-pg-r6/output`.
DP3's killed process group was confirmed gone; DP0/DP1/DP2 cleanup and source
cleanliness passed. Final inspection found ports 6290–6299 clear and GPUs
1/2/3/5 each with 97,853 MiB available, recorded in
`work/ft-nohca-scale-debug/final-resources.json`.

The original SGLang checkout remains clean on `codex/dev/ft-nohca` at
`898e5d677c5aa7a6ebf9071cc1cae35ecb4eb10f`. Diagnostic worktrees and artifacts
are retained. No full-suite PASS, repaired product behavior, or resolved
post-rejoin precision path is claimed by this investigation.

## Upstream self-pause investigation: graph-membership-r7

SGLang diagnostic commit `1d0534774b7b33cbb3a46a5145baedc568810754`
adds a 250-ms membership sample after the existing MLP collective/D2H wait.
It logs PG device/CPU and EP current/last masks and global token counts when
the sampled value changes. These additional small tensor reads can perturb
timing; no pause behavior or timeout was changed. Python compilation and
`git diff --check` passed before committing and syncing the exact source.
The Mooncake diagnostic wheel remains `c9bbcf615a22f3118e78cf3b0b086a5fb96842ec`.

At 18:45:34 UTC, all three survivors returned from MLP iteration 4876 after
PG auto-reconciliation. Each logged the same values:

| State | DP0 / DP1 / DP2 |
| --- | --- |
| PG GPU mask | `[1,1,1,0]` |
| PG CPU mask | `[1,1,1,0]` |
| EP current mask | `[1,1,1,1]` |
| EP last mask | `[1,1,1,1]` |
| Global token counts | `[0,0,0,0]` |

Thus the missing self-pause in this execution is not a rank failing to learn
PG membership. All survivors learned it, but the EP mask consumed by the
pause guard stayed unchanged. `MLPSyncBatchInfo.all_gather` masks inactive
PG metadata to idle and returns normally. The pause guard exists only after
`ModelRunner._forward_raw` and checks EP last/current membership loss.
An idle scheduler runs no model forward, so this guard is not reached.
The fast EP path updates its separate mask from EP kernel timeouts; unlike
the fallback path, it does not copy PG membership into EP during dispatch.

At 18:46:03 UTC, DP0/DP1 still received scale-down with `paused=False` after
MLP 47336 and entered the EPLB CPU barrier. DP2 entered MLP 47337 all-gather.
Native logs again show healthy-peer probes and the two sides of the wait cycle.
The causal sequence is now narrower: PG learns loss -> normal idle return
without local pause -> more MLP rounds -> command arrival splits participation.
This supports investigating a local membership-loss pause at MLP completion;
it does not establish that any proposed fix handles already-in-flight peers.

The case also has an independent coverage gap. Its stream completed all 64
tokens with `finish_reason=length`, `[DONE]`, HTTP 200 and e2e latency 0.772 s.
Before PG failure detection, sampled global tokens were already all zero.
`sg_wait_stream_decode_rank` polls once per second and only proves that a
decode token appeared previously; it does not reject an already completed
stream. The process-stop helper sends TERM after this gate. Therefore this
sample exercises an idle fault, not proven in-flight EP interruption.
This test gap does not excuse the product's idle membership-loss pause gap.
No forward-completion process-exit explanation is needed for the survivor hang.

The failure is timing-dependent at command arrival; the demonstrated local
pause coverage gap is a concrete code path, not unexplained Mooncake noise.
A collective timeout could bound a wait, but must return control/error in a
way the scheduler can consume. Current PG liveness probes return `dead=0`
for the missing healthy participants and keep waiting; that is not equivalent
to an operation deadline that returns an error. No timeout workaround was added.

The run finished FAIL (42/44 assertions) at 18:47:35 UTC. Full artifacts are
in `work/ft-nohca-scale-debug/artifacts/graph-membership-r7/output`.
Owned process cleanup, killed-rank disappearance and source cleanliness passed.
The final resource check found ports 6290-6299 clear and GPUs 1/2/3/5 each with
97,853 MiB available; evidence is in
`work/ft-nohca-scale-debug/membership-final-resources.json`.

## Minimal local self-pause fix

SGLang `00bcae5e09e8c1a6cc96a69e7c4a6b947f689bb1` adds a membership-loss
check after MLP sync, under FT pause strategy. It compares the PG active mask
with `ElasticEPState.last_active_ranks`, the installed EP topology, and raises
`PG membership loss detected after MLP sync` for a newly lost participant.
The existing scheduler exception handler enters self-pause; its paused loop
skips scheduling/MLP sync. The fix does not copy PG state into EP, introduce
rank broadcasts, coordinate pause commands, or change collective timeouts.
After successful scale-down, the installed topology no longer includes the
removed rank, so the same inactive PG entry does not cause another pause.

The static case now requires all surviving ranks to become unhealthy before
scale-down (server_tool `6129c0f`), replacing its old healthy-survivor assertion.
The 400-token stream update is server_tool `ac82c15`; it does not alter the
short deterministic precision requests.

`static-mlppause-r1` failed before service startup with exit 127 because the
local shared shell helper had CRLF line endings. Its Git blob already had LF;
the working-tree scripts were normalized to LF without changing their content.
This run provides no product validation.

`static-mlppause-r2` passed all 35 assertions with the diagnostic Mooncake wheel:

- 01:21:19 UTC: idle kill of DP1, PG fault reconciliation begins.
- 01:21:49: DP0/DP2/DP3 report the new MLP membership-loss exception.
- 01:21:50: status is unhealthy/dead/unhealthy/unhealthy. All three receive
  scale-down with `paused=True`, at MLP `(767, done)`.
- 01:21:57: all three finish EPLB and acknowledge scale-down.
- 01:22:02: all three survivor output checks pass; no repeat pause on removed DP1.
- 01:22:08: owned-process cleanup and source cleanliness pass.

Artifacts are under `work/ft-nohca-scale-debug/artifacts/<run>/output`.
The debug profile was then restored to the original Mooncake wheel from
`mooncake-nightly-cu13-torch213/wheel-r2`, source `d727290c86e4c821a6fc4c22848ae5c0f269f4f5`,
SHA-256 `2bba26627ee25372d07d6f15bd0f2407df0a6c447ad55bfbb55a828dbf9ac21e`.

`static-mlppause-r3-original-wheel` also passed 35/35 at 01:24:39 UTC.
DP0/DP2/DP3 all reported the MLP membership-loss exception at 01:24:21 and
received scale-down with `paused=True`, MLP `(741, done)`. All three survivor
precision checks, cleanup and source cleanliness passed. This establishes
two cold successes for the static pause path, without a native Mooncake fix.

`graph-mlppause-400-r1` uses the same SGLang fix and original Mooncake wheel.
The stream was aborted at 81 completion tokens with `SchedulerFault` / status
503 in its final SSE record, rather than completing the requested 400 tokens.
At 01:26:28 UTC all survivors returned MLP 3379 with PG mask `[1,1,1,0]`,
EP current/last `[1,1,1,1]`, and global tokens `[1,0,0,0]`. All self-paused
through the new PG check. At 01:26:56 all three received scale-down with
`paused=True` at `(3379, done)`; apply completed in 7.940 seconds at 01:27:04.
Post-shrink DP0 generation and its registered precision oracle passed.

The later rejoin stage exposed the previously unresolved automatic-EPLB hang
with a more specific signal: replacement DP3 reset EP current/last to
`[1,1,1,1]` at 01:27:48; after its first local request, at 01:27:50, current
remained `[1,1,1,1]` but last became `[1,2,1,1]`. The last tensor retained
the same pointer `132428895196160`. This makes `torch.equal` false while the
membership-loss boolean test stays false; DP3 alone enters `force=False` EPLB
and waits in its pre-barrier. The other ranks continue into MLP sync.
Python source has no explicit assignment of 2 to the last mask. The writer
has not been identified, so memory corruption or CUDA Graph buffer lifetime
must remain hypotheses, not an established root cause. This does not invalidate
the observed idle self-pause repair or establish complete rejoin correctness.

The graph run finished FAIL at 01:30:17 UTC with 63/65 assertions. The failed
behavioral gate is `recovered_dp3` (`curl_rc=52 HTTP=000`); `case_result` also
fails. All four owned process-group cleanup gates and source cleanliness passed.
Final inspection found ports 6290-6299 clear and each selected GPU with
97,853 MiB available, recorded in `work/ft-nohca-scale-debug/mlppause-final-resources.json`.
No additional cold runs were stacked after this distinct failure: the next
rejoin experiment needs targeted evidence of the writer to the last-mask tensor.

## Successful code comparison and history

The historical `60a8a34d51` full-suite success used DeepSeek, not this Qwen profile.
FT manager and elastic-EP control flow match the current code; scheduler changes
are formatting, and model-runner differences in the compared region are logging.
The old multi-kill success spent ~54 seconds before completion but only ~0.33
seconds in EPLB. No equivalent historical Qwen CUDA Graph PASS was established.

Historical references are hypothesis sources, not proof:

- [#36](https://github.com/gaidandawang-afk/stackoverflow/issues/36): old central
  pause delivery split collective participation; current pause architecture differs.
- [#38](https://github.com/gaidandawang-afk/stackoverflow/issues/38): post-rejoin
  stale collective data and request timeout; historical root cause remained unknown.
- [#43](https://github.com/gaidandawang-afk/stackoverflow/issues/43): in-flight
  fault EP phase/buffer divergence; equal active masks alone did not establish
  phase agreement. Rebuilding the EP buffer was an unsuccessful prior workaround.

No experience-pool changes or external publication were made.
