# FT no-HCA failure investigation, 2026-09-11

This is a diagnostic record, not a replacement for the branch validation report.
The original two failures remain failures unless their original contract is rerun.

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
