# Post-shrink DP0 HTTP 503 investigation

Scope: this report diagnoses an **in-flight kill followed by successful
scale-down and a failing resumed request**. It does not diagnose the old
request-free static-kill barrier/allgather split. No extended static observation
was performed here. EP timeout stayed 10s, FT control timeout 60s, case control
wait 90s; the 40s gate is fault timing, not a timeout extension. The outer 900s
limit does not mean failures were observed for 900s: failed assertions clean up.

Original failure: `graph-recorder-keep-r2`, SGLang `fd74ecab2f`, original
Mooncake `d727290c` wheel. This is separate from the confirmed rejoin recorder
use-after-free. The run stopped before replacement DP3 startup.

## Original timeline (UTC)

- 01:55:21: kill owned DP3 during the 400-token stream.
- 01:55:30: DP0 and DP2 report `Elastic EP membership loss detected before EPLB`.
- 01:55:51: DP1 reports `PG membership loss detected after MLP sync`.
- 01:56:30: scale-down completes after 10.575 seconds. All three survivors
  acknowledge and log PG/EP/last masks `[1,1,1,0]`.
- 01:56:31: manager reports three healthy survivors. Inactive DP3 route rejects
  correctly. The next DP0 request starts.
- 01:56:41: DP0 request receives HTTP 503, `Request discarded during fault
  tolerance recovery.` The manager receives another DP0 pre-EPLB membership-loss
  exception. DP1 and DP2 are observed at MLP `(5687, wait_mask)` afterward.

The manager timestamp alone does not locate the original throw. A ten-second
delay matches the configured EP dispatch/combine timeout, but does not distinguish
an intrinsic transport timeout from a rank that never entered matching forward.
No exact lost-rank mask or throw-site traceback was recorded in this original run.

## Instrumentation and comparison

`1534c139c1` logs the EP-loss guard masks/pointers/forward mode, prints the
scheduler throw traceback before abort handling, and arms existing forward-phase
mask snapshots after scale-down. `30166a6e50` records local token count and the
complete gathered MLP rows for active steps, plus a 32-step CPU history at faults.
Both revisions are diagnostics, not functional recovery fixes.

| Run | Source | Result and useful distinction |
| --- | --- | --- |
| `postshrink-mask-r1` | `1534c139c1` | PASS 78/78. All three survivors first pause after MLP sync, unlike the mixed EP/MLP fault paths in the original failure. |
| `postshrink-mlpdata-r2` | `30166a6e50` | PASS 78/78. Again all survivors first pause after MLP sync. Fifty post-shrink active MLP entries per survivor have matching cross-rank rows and correct self-row token counts. |

These passes do not establish that the intermittent original failure is fixed.
They also differ at the fault-entry path. Both runs cleaned owned processes,
passed source cleanliness checks, and left ports 6290–6299 clear. Their resource
inventories are retained in each output directory as `final-resources.json`.

## Targeted forward-window fault

`38595daba9` adds an opt-in, task-local pre-forward gate on original rank 3.
The diagnostic wrapper arms it only after observing a decode token, waits up to
10 seconds for entry, then kills the owned rank-3 group. The hook holds rank 3
for up to 20 seconds, allowing peers to enter EP while it has not launched the
matching forward. Ordinary tests never create the arm file. This changes fault
timing, not recovery semantics, and is not a substitute for the original case.

Wrapper: `work/ft-nohca-scale-debug/forward-gate-case/run.sh`.
Run `postshrink-forwardgate-r3` failed before kill: the wrapper wrote the arm
file to WORK, but the source hook read OUTPUT. The 400-token stream completed;
this is a diagnostic-wrapper error, not a product failure. Owned processes were
cleaned. Correcting the wrapper to OUTPUT produced `postshrink-forwardgate-r4`,
PASS 79/79: all three survivors first threw from EP with mask `[1,1,1,0]`.
Fifty post-shrink active MLP entries per rank agreed. Final resources were clear.

## Mixed fault-exit reproduction

`f0ea534ea4` adds an opt-in 40-second rank-1 gate after MLP all-gather, before
the existing PG-loss check. The wrapper waits for gate entry before killing
owned DP3. No mask is fabricated. This intentionally widens the mixed-exit
window; it does not establish the natural reproduction frequency.

`postshrink-mixedgate-r5` reproduced the post-shrink HTTP 503 (49/51 assertions).
Timeline, UTC, 2026-09-11:

- 02:51:36: DP1 gates at MLP sequence 3799; DP0/DP2 enter forward.
- 02:51:37: owned DP3 is killed.
- 02:51:56: DP0/DP2 throw from EP; EP mask `[1,0,1,0]`, PG/last all ones.
- 02:52:16: DP1 exits gate. PG GPU/CPU are `[1,1,1,0]`; EP/last all ones.
  It detects DP3 loss and throws after MLP, without this forward's EP calls.
- 02:52:42: scale-down completes; survivor PG/EP/last masks `[1,1,1,0]`.
- 02:52:43: all survivors report identical MLP sequence 4231 rows and enter
  forward. DP0 is EXTEND, DP1/DP2 IDLE. DP1 returns in the same second.
- 02:52:53: DP0/DP2 return with EP `[1,0,1,0]` while PG/last stay `[1,1,1,0]`.
  DP0 throws again and the request receives HTTP 503.

This rules out mismatching gathered MLP rows for the captured failing request.
It does not yet prove why DP1 returns early or that native transport itself is
faulty. The next instrumentation (`8c397a49ad`) logs first post-shrink Python
EP dispatch/combine calls, without extra GPU synchronization. Existing phase
mask reads already synchronize. Run: `postshrink-epcalls-r6`.

Run r6 (03:05:25–03:07:54 UTC) reproduced HTTP 503, 49/51 assertions.
Every survivor issued 48 distinct dispatcher calls and 48 combines after
scale-down, all native fast path (`fallback=False`, `first=False`). DP1 and
DP2 returned at 03:07:35 with mask `[1,1,1,0]`; DP0 returned at 03:07:45 with
EP `[1,0,1,0]`, PG/last `[1,1,1,0]`. Thus DP1 did not skip its model layers or
Python EP calls. Unlike r5, DP2 did not lose DP1; do not merge their timelines.
The captured MLP rows again agree. Cleanup and resource checks passed.

## Native signal investigation (pending)

Historical knowledge-base issue
[43](https://github.com/gaidandawang-afk/stackoverflow/issues/43) describes the
same post-shrink symptom, but explicitly lacks per-failure signal/phase proof.
It is a hypothesis source, not proof for this run.

The exact original Mooncake source uses two signal buffers. Dispatch and combine
alternate buffers, clear the next buffer, and wait for nonzero receive signals.
Dispatch sends negative token counts using remote atomic-add; combine sends 1.
Recovery reconnects peer metadata but does not clear these receive signals.
If a survivor skips EP while peers have already sent to it, stale signals are
a possible cause; the current evidence has not yet verified this mechanism.

Mooncake diagnostic branch `codex/debug/ft-nohca-ep-signals`, based directly on
original `d727290c`, commit `1abfc2b17c`: read-only snapshot of both receive
signal arrays and host buffer index/epochs; opt-in first-two-layer GPU cleanup
traces; timeout source/signal traces. SGLang `36416bf7d4` takes the snapshot
after scale-down before resumed forward. This deliberately adds observation
overhead; no functional recovery change is included. Independent wheel build:
profile `ft-nohca-ep-debug`, run `ep-signals-r1`.

## Native snapshot result

Wheel build r1 passed (CUDA 13 / torch 2.13, SHA-256
`f0f8cdc52d6584b568ec9942b4585b98db3cafd38648bce27df8dbf44a86e54a`).
`postshrink-signals-r7`, SGLang `36416bf7d4`, reproduced 503 (49/51 assertions),
03:14:09–03:16:38 UTC. Captured MLP rows agree; cleanup/resource checks passed.

After scale-down, before the resumed request:

| Rank | Host buffer index / epochs | Buffer 0 (next dispatch) | Buffer 1 |
| --- | --- | --- | --- |
| DP0 | 0 / [480,480] | all 256 slots zero | first combine slots by peer [1,0,1,0] |
| DP1 | 0 / [480,480] | 192 slots -1, 64 slots zero; first dispatch slots [-1,0,-1,-1] | all 256 slots one |
| DP2 | 0 / [480,480] | all 256 slots zero | first combine slots by peer [1,0,1,0] |

This disproves *host buffer-index/epoch divergence* as the explanation for r7.
It proves stale receive signals survive on the rank that skipped the faulted EP
forward. The current dispatch buffer on its peers is clean.

DP0's first dispatch cleanup observes its combine slot for DP1 already equal
to 1, although the paused snapshot showed 0; it then clears that slot. In the
following combine, the same peer slot is 0. DP1/DP2 complete forward at 03:16:20;
DP0 loses DP1 from EP and throws at 03:16:30 while PG/last remain `[1,1,1,0]`.
DP0 buffer-1 base is `0x71d6c2200c00`, peer-1 first expert slot is base+256 bytes.

The first diagnostic version sampled timeout printing only for local expert 0.
Another expert can set the shared active bit first, so absence of that sampled
line does not locate the final timeout phase. Mooncake `935490be` therefore
records every actual timeout setter and samples first/last two layers with a
96-phase device trace budget; build run `ep-signals-r2`. No recovery change.
`clock64()` values must not be ordered across different SMs/GPUs; the analysis
uses stream ordering, buffer addresses, phase budget and host log boundaries.

## Final mixed-exit evidence and matched control

Mooncake wheel r2 passed build acceptance, source `935490beb3`, SHA-256
`b1832c2de61bed5758a74d6a9bf5f7cad276b8887c779de86985a7c37942eb1d`.
SGLang remained `36416bf7d4` for both runs below.

`postshrink-signals-r8` (03:21:47–03:24:22 UTC) reproduced 503, 49/51 assertions.
The two failures are `after_scale_down_dp0` (503 instead of 200) and case result.
DP1 had 192 stale dispatch signals (191 values -1 and one -2); peers had none.
All host indices/epochs were 0/[480,480]. At 03:24:02 scale-down completed with
all PG/EP/last masks `[1,1,1,0]`. The request began at 03:24:03; MLP rows agree.

DP0's first dispatch sees a newly arrived DP1 combine signal equal to 1 before
clearing it; its following combine sees 0 in that peer slot. The same pattern
appears in the sampled final two layers. All ranks issued all 48 dispatch/combine
pairs. DP1 finished at 03:24:03; DP0 and DP2 waited until 03:24:13.
Native timeout setters explicitly identify **combine, src=1, budget=0**.
The trace starts at 96 and decreases once per dispatch/combine, so this is the
48th layer's combine. Timeout addresses equal buffer-1 base + expert*4, with
expert in [64,127], exactly DP1's expert range. The kernel then zeros active[1],
causing the SGLang guard/503. Artifact `signal-chain-verification.json` checks
the snapshot, call counts, fresh signal cleanup and exact timeout slot mapping.

Mechanism supported by source and the failed trace: skipping the faulted EP
forward leaves previously received valid completion signals in DP1's buffers.
After membership is restored, nonzero signals are accepted without identifying
their generation. DP1 can progress using old signals and send its combine
completion before its peer clears that receive buffer. Subsequent signals can
satisfy the wrong layer's wait; the final combine has no later signal to consume
and times out. This is a native EP signal-lifecycle failure triggered by timing,
not evidence of host index/epoch divergence or a missing Python forward.

`postshrink-signals-control-r9` (03:24:59–03:28:05 UTC) uses the same source,
wheel, parameters and original full assertions, but gates the killed DP3 before
forward so all three survivors enter EP and exit through EP loss. All three
next-dispatch signal arrays are entirely zero after scale-down; indices/epochs
are again 0/[480,480]. The resumed request and full rejoin pass, **79/79**.
Fifty active MLP entries per survivor agree. This is an in-flight control,
not a static-kill test and not a validated production fix.

Both runs have passed targeted cleanup/resource checks, retained provenance,
and `final-resources.json`. No services remain. Diagnostics only were added;
no recovery protocol, rank-fault broadcast, or production fix was introduced.

Run r5 cleanup assertions passed, ports 6290–6299 were clear, selected GPUs
had 97853 MiB free each, and remote source was clean. Evidence is retained as
`output/final-resources.json` and `output/mlp-data-analysis.json`.

All artifacts are under `work/ft-nohca-scale-debug/artifacts/<run>/output`.
The comparison script is `work/ft-nohca-scale-debug/analyze_mlp_data.py`.
No experience-pool entry has been added and no external message has been sent.
