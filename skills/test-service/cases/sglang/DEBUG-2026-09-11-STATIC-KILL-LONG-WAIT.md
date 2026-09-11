# Static kill: extended observation

This investigation is separate from POSTSHRINK-503 inflight experiments. After the
initial readiness and baseline request finish, all four ranks must report zero
MLP tokens and unchanged forward-entry counters for three seconds. DP3 is then
killed. Only FT status reads and one scale_down apply are allowed afterward.
No post-kill generation, health_generate, rejoin, or injected rank delay is used.

## Controlled inputs

- Isolated source branch: `codex/debug/ft-nohca-static-observe`.
- Old failing source: `1d0534774b7b33cbb3a46a5145baedc568810754`.
- Baseline under observation: `b7901322439c50568b9370eeb8d707d4413a457f`;
  the only added source change logs entry into model forward.
- Historical Mooncake PG diagnostic source: `c9bbcf615a22f3118e78cf3b0b086a5fb96842ec`.
- Wheel SHA256: `7bf80cf3a545339f824cf103838a966ca06fd807b8855d93215ad44091bb3334`.
- Qwen FP8, DeepGEMM, static dispatch, decode graphs, no overlap, redundancy 128,
  mem_fraction_static 0.55, seed 468112651. GPU IDs 1,2,3,5; ports 6260–6269.
- FT command timeout 600 seconds; observation 720 seconds after apply, even on
  failure. Successful recovery is observed for another 60 seconds.
  Unattended pause timeout 1200 seconds; outer run limit 1800 seconds.
- Task-local contract and observer: `work/ft-nohca-static-debug/case/` and
  `work/ft-nohca-static-debug/observer.py`; each run records its exact inputs.

## Results

### static-old-long-r1: no reproduction; observer defect

UTC: idle confirmed 03:45:30; DP3 confirmed gone 03:45:31; apply accepted
03:46:29; all three scheduler ACKs at 03:46:37; completed API status at
03:46:39. Status remained completed for 205.173 additional observed seconds.
Survivor forward counters remained `[19,19,19]` throughout the post-kill window.

The observer initially compared the API request ID with scheduler ACK IDs.
The manager creates a distinct internal command ID, so that comparison was
incorrect. Independent re-analysis correlates the single scale_down dispatch
with all three ACKs and checks the external request ID against API completion.
The observer was terminated after this evidence was collected; the raw case
result remains `exit_143`, not PASS. The case EXIT trap confirmed cleanup of
all survivor groups and clean source. The recorded runner stop did not stop the
separately grouped case; its owned observer PID was subsequently verified and
terminated to invoke the case cleanup. No owned processes remained afterward.

Evidence root: `work/ft-nohca-static-debug/artifacts/static-old-long-r1-final/`.
`independent-analysis.json` contains the correlation and observation interval;
raw node0/node1/node2 ACK lines are 242/125/127. The original observer input and
its incorrect ACK booleans are preserved. Later runs use corrected correlation.

### static-old-long-r2: PASS, no reproduction

Same source and runtime. Corrected observer correlates internal command
`d672c96bb498404b83d9df974da29ee0` with the three scheduler ACKs at 03:52:46 UTC.
Completed API status first sampled 10.008 seconds after apply; another 60.054
seconds were observed. Survivor forward counts stayed `[20,20,20]`. Case exit
was zero. All cleanup checks passed; independent process/port checks found no
run-owned processes and ports 6260–6269 clear, with 97853 MiB available on each
selected GPU before the next run.

Evidence root: `work/ft-nohca-static-debug/artifacts/static-old-long-r2/`, including
`independent-analysis.json`, `resource-check.json`, and raw output/provenance.

### static-old-long-r3: PASS, no reproduction

Same source and corrected observer. Internal command
`09e18d5be3d54ecfa92916815f6a2f0b` was ACKed by all survivors at 03:57:20 UTC.
The completed status was observed at 10.008 seconds after apply, followed by
the full 60-second success window. Forward counts stayed `[19,19,19]`.
Cleanup, process ownership and port checks passed before the next cold run.
Evidence root: `work/ft-nohca-static-debug/artifacts/static-old-long-r3/`.

After three non-reproductions, the unchanged old-code cold-run budget was
extended to ten attempts, stopping additional attempts on the first split.
This changes only repetition count, not fault timing or rank behavior.

### static-old-long-r4: PASS, no reproduction

Same old source. All three ACKs at 04:01:05 UTC, completed status at 10.008
seconds after apply and 60.047 seconds of subsequent observation. Forward
counts stayed `[20,20,20]`. Final evidence and cleanup/resource checks are in
`work/ft-nohca-static-debug/artifacts/static-old-long-r4-final/` (an earlier
fetch under the non-final name preceded cleanup and is preserved separately).

### Targeted command skew

After four natural non-reproductions, the remaining natural attempts were
replaced by a targeted reproduction of the already observed command ordering.
Commit `4c10660138a988c0fa206714e1423dd75b432b23` adds seven diagnostic lines:
when explicitly enabled, the DPC waits 20 ms before sending scale_down to DP2,
after sending it to DP0/DP1. No post-kill request is introduced. The intent is
to expose the existing barrier/next-MLP split and observe its later state,
not to estimate its natural probability. The same timing perturbation must
be retained for the minimal post-MLP-check comparison.

Contract: `work/ft-nohca-static-debug/command-skew-case/`.

`static-old-skew20-r1` exited at shell startup because the new local wrapper
had CRLF line endings (`pipefail\r: invalid option name`); no service started.
The wrapper was corrected to LF and retried under a new name.

`static-old-skew20-r2` reproduced the historical split with source `4c10660138`:

- 04:05:30 UTC: all ranks idle; forward counters `[20,20,20,20]` stable.
- 04:05:31: owned DP3 group confirmed gone.
- 04:06:28: scale_down accepted. DP0/DP1 receive it with `paused=False` after
  MLP 55840 and enter the EPLB pre-barrier. The 20 ms delay ends and the DPC
  logs that it has sent the command to DP2 in that same second.
- DP2 instead waits in MLP 55841. Native PG traces show DP0/DP1 in
  `mooncake_pg_3`, op 6 (Barrier), missing DP2's signal; DP2 is in
  `mooncake_pg_4`, op 3 (AllGather), missing DP0/DP1 signals. Probes say
  `dead=0`; the command is no longer being withheld by the timing probe.
- Through the 590-second sample, positions and forward counters remain unchanged;
  no ACK arrives. All three scheduler PIDs remain present.
- At 04:16:28, manager logs `elapsed=600.001 remaining=[0,1,2]`, then a
  TimeoutError and `kill_process_tree` for its own process 738988. DP0's
  scheduler disappears and API connections are refused. This precedes test
  cleanup; it is the service's fail-stop path.
- At 04:16:28.902, DP2's native PG probe reports DP0 dead, then probes DP1
  alive. DP2 still waits for DP1 in AllGather; DP1 still waits for DP2 in
  Barrier. This persists through the final 720.694-second observation.
- At 04:18:29 the observer records failure and completes the requested window;
  only then does case cleanup run. The run finishes at 04:18:31, exit 1.
  The no-forward and full-observation assertions pass; scale_down completion
  fails. Source, process and port cleanup checks pass afterward.

Final artifacts: `work/ft-nohca-static-debug/artifacts/static-old-skew20-r2/`.
`timing-evidence.json` records the window, raw line references, 59 process
samples, and native wait samples (59 from DP0, 72 from DP1, 73 from DP2).
`resource-check.json` verifies cleanup. Node0 timeout and process-tree kill
are at lines 518 and 543; node2's DP0-death probe is at line 291, followed by
alive-DP1 probes through line 330. The independent forward count analysis
confirms `[20,20,20]` before and after the entire observed fault window.

The selected PG source checks peer liveness after approximately 10 seconds;
when the peer is alive, it leaves `task_done=false`, resets the timer, and
keeps waiting. Thus its 10-second setting is not a promise to return an error
for a healthy peer that entered a different collective. This source reading
is consistent with the repeated native probes; it does not establish an
infinite runtime outcome.

Comparison commit `677a203da01baa12b9572b470d37253973bb410d` adds only the existing
17-line post-MLP membership-loss check on top of `4c10660138`. It was deployed
only after the old-code observation completed and owned resources were clear.

### static-fixed-skew20-r1: new pre-command static failure

The first comparison **does not validate the minimal check as sufficient**.
It fails before any scale_down dispatch, so the configured command-send delay
is never executed. There is no post-kill forward.

- 04:21:10 UTC: idle confirmed, counters `[19,19,19,19]`; DP3 killed and
  confirmed gone at 04:21:11.
- DP0's native log reports a failed transfer to DP3 during MLP 7617 and enters
  PG auto_sync at 04:21:10.305; it remains there until 04:21:40.313.
- By 04:21:20, DP1 has already entered MLP 7618. Its native PG trace still has
  epoch 2 and DP3 active, but it waits for DP0/DP2 signals. Its previous
  post-MLP check's exact operands were not logged in this source revision.
- At 04:21:40, DP0 and DP2 return from MLP 7617 with GPU/CPU PG masks 1110,
  EP/last masks 1111 and zero tokens. Manager records a post-MLP membership-loss
  exception from each. Their event loops set self-pause; DP1 remains in 7618.
- The original observer's pre-apply wait was only 180 seconds. Before it
  expired, its exact run-owned PID 748328 was verified and SIGSTOPed to preserve
  the services. No scheduler was externally paused or signalled. An independent
  read-only observer continues GET status and log sampling until 720 seconds
  after kill. The original observer will then be resumed to exit and clean up.
- Through 722.855 seconds after kill: DP0/DP2 remain stopped at MLP 7617, DP1 at 7618,
  counters `[19,19,19]`, no apply request file; API statuses are
  unhealthy/healthy/unhealthy/dead. No ACK timeout occurs because no command
  was issued. The verified observer was then SIGCONTed, exited its expired
  readiness wait, and invoked owned cleanup. Run exit 1 at 04:33:34.

Early evidence: `work/ft-nohca-static-debug/artifacts/static-fixed-skew20-r1-preserved/`.
Preservation action: `work/ft-nohca-static-debug/preserved-fixed-r1.json`.
Extended read-only samples: `work/ft-nohca-static-debug/preserved-timeline.jsonl`.
Final artifacts: `work/ft-nohca-static-debug/artifacts/static-fixed-skew20-r1/`,
including copies of the preservation/resume actions, 35 additional read-only
samples, `preserved-analysis.json`, and successful cleanup/resource checks.

Diagnostic-only commit `0a4bf7eff6` retains the same check and records its last
16 input/result tuples per rank (MLP sequence, time, expected mask, observed PG
mask, and boolean loss). The existing stalled-position daemon dumps this ring.
This adds diagnostic host copies and can perturb timing; it is intended to
capture exact operands, not to measure the natural failure rate. It was synced
only after the preserved `677a203da0` experiment and cleanup finished. Pre-apply waits
are also extended to 720 seconds, with samples and an explicit failure result.

`static-check-trace-r1` uses this diagnostic source and the original static
wrapper, with no command-send delay enabled. It passed: all ranks checked
expected=1111/observed=1111/loss=false at MLP 8005, then
expected=1111/observed=1110/loss=true at 8006. All three reported the post-MLP
exception before dispatch, received scale_down with `paused=True`, and ACKed
at 04:37:33. Completed status was observed for another 60.053 seconds;
forward counters remained `[20,20,20]`. All 42 case assertions and 9 independent
causal checks passed. Cleanup/resource checks passed.

Evidence: `work/ft-nohca-static-debug/artifacts/static-check-trace-r1/`, including
`causal-checks.json`, `timing-evidence.json`, and the raw `FTDBG mlp_checks` rings.
This is a successful control, not proof that the previous counterexample is
fixed. `static-check-trace-r2` also passed all 42 runtime assertions and 9 causal
checks: all ranks paused at MLP 7226, ACKed at 04:42:18, and maintained completed
status for 60.045 seconds with forward counters `[20,20,20]`.

At the user's direction, subsequent static observations are capped at 180
seconds total from kill, including both pre-apply and post-apply phases.
Controller timeout is 120 seconds and pause timeout is 180 seconds. Successful
recovery requires another 10 seconds of confirmation within that window.
Model startup is outside the fault observation window; the outer runner limit
is 600 seconds. The earlier 720-second observations above are historical and
must not be reused as the current contract.

`static-check-trace-r3` passed all 42 runtime assertions and 9 causal checks with
this shorter contract. All ranks paused at MLP 7854 and ACKed at 04:47:24.
Confirmation ended 77.271 seconds after kill, including 10.007 seconds of
completed-state confirmation. Forward counters remained `[20,20,20]` and owned
process/port cleanup passed. Artifacts are under the corresponding run names
in `work/ft-nohca-static-debug/artifacts/`.

Diagnostic commit `ea08df12e8` removes the two additional per-step host copies
from the scheduler path. It retains the already-computed boolean tensors in
the ring; the stalled-log daemon reads them on an independent CUDA stream.
The loss predicate and pause behavior are unchanged. This reduces an identified
source of tracing overhead; whether that overhead affected reproduction is
unproven. `static-check-trace-r4` used this revision with the same static case
and 180-second observation limit. It completed at 04:54:27, 78.281 seconds after
kill, including 10.010 seconds of completed-state confirmation. All ranks logged
expected=1111/observed=1111/loss=false at MLP 7046, then
expected=1111/observed=1110/loss=true at MLP 7047. All ACKed at 04:54:16;
forward counts remained `[19,19,19]`. Owned processes and ports were cleared.
Exact last-check operands in a failed traced
run remain the missing evidence; passing traced rounds do not invalidate the
minimal-check counterexample above.

## Completion-mask instrumentation

At the user's request, diagnostic source `212aa2de34` adds a separate immutable
boolean PG mask snapshot immediately after the existing MLP collective/D2H wait,
before the periodic membership logger and the pause predicate. The recent ring
now logs named fields `mlp`, `return_ns`, `return_active`, `check_ns`, `expected`,
`observed`, and `loss`. Host timestamps identify the sampling boundary; they are
not GPU kernel timestamps. The original predicate is unchanged. The existing
loss synchronization completes both snapshots before the daemon reads them.

`static-return-mask-r1` passed with all three ranks returning MLP 8428 with
`return_active=1110`, then checking `expected=1111`, `observed=1110`, `loss=true`.
MLP 8427 had 1111 at both sampling points on every survivor. No cross-rank
differences were found in the retained common sequences. Runtime and causal
checks passed, including no post-kill forward, and owned cleanup passed.
Raw logs and `return-mask-comparison.json` are in
`work/ft-nohca-static-debug/artifacts/static-return-mask-r1/`.
This is a control observation, not confirmation of the failing path.

`static-return-mask-r2` also passed runtime and causal checks. All survivors
returned MLP 7724 with 1110 and checked the same 1110 against expected 1111;
each raised the pause exception. No differences occurred in the retained common
sequences. Its raw logs, comparison JSON and successful cleanup evidence are
saved under the corresponding artifact directory. These passes do not establish
that local PG snapshots are always consistent across ranks.

`static-return-mask-r3` completed successfully at 05:34:01, with the same mask
and predicate results on all three survivors at MLP 8004. Forward counts stayed
at `[20,20,20]`; cleanup checks passed. The three-run completion-mask trace budget
has produced three successful controls and no failing trace. The hypothesis
that the leading rank in the earlier failure read 1111 while its peers read
1110 remains unconfirmed. Do not change the recovery mechanism on the assumption
that these new observations proved that hypothesis.

## Repetition of the requested effective fixes

Source `340fc981c2` removes the new check-history and completion-mask tracing,
restoring the original post-MLP predicate from `677a203da0`, and applies the
recorder-preservation change from `fd74ecab2f`. Its entire diff against
`677a203da0` is the recorder change (one file, 3 additions and 7 deletions).
Earlier MLP position/membership, forward-count and native PG diagnostics remain.
The earlier static-only branch did not contain the recorder fix; although this
static case does not execute rejoin, its runs must not be described as testing
the combined fixes.

Five cold static repetitions are run serially without further source/config
changes, under `static-effective-r1` through `static-effective-r5`. The ignored
contract is `work/ft-nohca-static-debug/effective-case/TEST.md`; the total
post-kill observation limit is 180 seconds. No post-kill requests or injected
command delay are used. Per-round provenance, assertions, original logs and
resource checks are retained in matching artifact directories. Successful
rounds additionally require the nine independent pause/command/ACK causal checks.
The local batch summary is `work/ft-nohca-static-debug/effective-repeat-results.json`.

All five repetitions completed on the same source and configuration:

| Run | Result | Common MLP at command receipt | Seconds from kill through confirmation |
| --- | --- | ---: | ---: |
| static-effective-r1 | PASS | 7703 | 78.293 |
| static-effective-r2 | PASS | 7476 | 78.291 |
| static-effective-r3 | PASS | 8669 | 77.284 |
| static-effective-r4 | PASS | 8123 | 82.291 |
| static-effective-r5 | PASS | 6847 | 79.279 |

Every round passed 42 runtime assertions, nine causal checks and the resource
cleanup check. No survivor forward counter advanced after kill. The empirical
split count for this fixed version is **0/5**, not evidence of a zero underlying
failure probability or a completed root-cause diagnosis. The earlier failure
and instrumented controls remain separate results.

## Published follow-up and code inventory

The user authorized direct publication of the unresolved findings. They were
published and read back for exact-body verification as
[issue #49](https://github.com/gaidandawang-afk/stackoverflow/issues/49), with
`symptom-only` and `blocker` labels. The issue explicitly separates confirmed
wait behavior from missing failing-check inputs and unimplemented candidate
solutions; it includes both five-run effective-code campaigns.

At `340fc981c2`, the diff against `898e5d677c` spans six files (+162/-9).
The functional extraction consists only of the 17-line post-MLP loss predicate
in `scheduler_components/dp_attn.py` and the recorder-preservation edit in
`model_executor/model_runner.py` (+3/-7). Other hunks are diagnostic logging,
MLP position/membership sampling, the stalled-position thread, debugger ptrace
permission and the optional command-delay injection. No new consensus,
collective-abort or dummy-forward implementation exists in this branch.
The current debug branch and its artifacts remain preserved. This inventory is
not a claim that the residual issue is solved or that a stripped production
patch has already been tested.

## Historical reference

[Issue #36](https://github.com/gaidandawang-afk/stackoverflow/issues/36) records
the earlier pause-command/MLP-collective split. That case included a post-kill
request, so it supports the control-flow failure class but cannot replace this
static run. Its recorded snapshot had no verified fix. Issues #21 and #22
describe different request-boundary park/resume and sequential-shrink cases;
their proposed actions are not imported into this experiment. Retrieved issue
snapshots are saved under `work/ft-nohca-static-debug/history/`.

## Interpretation limits

An old-code successful run does not disprove an intermittent communication
split. The historical `graph-membership-r7` split remains a separate finite
observation: DP0/DP1 waited in EPLB barrier and DP2 in the next MLP allgather
until cleanup. Its subsequent unobserved state must not be inferred from an
inflight experiment or from a passing static run.
