# Inflight kill repetitions on the effective fixes

Source branch: `codex/debug/ft-nohca-static-observe`, exact commit
`340fc981c2486cbbfcde639810c101484e902ccd`. This is the same source as the five
static-effective runs: preserve the recorder during rejoin and retain the
original post-MLP pause predicate, without the later check-ring/mask snapshots.
The older position/membership and native PG diagnostics remain enabled.

The task-local contract and scripts are under
`work/ft-nohca-static-debug/inflight-effective-case/`. They derive from the
committed CUDA-graph kill/scale-down/rejoin case but stop before rejoin, and add
known-output checks on DP1 and DP2 after DP0. These runs test inflight kill and
scale-down recovery, not rejoin. They use the same profile, 128 redundant experts,
FP8 Qwen/DeepGEMM, decode-only graphs, disabled overlap and historical PG wheel
as the preceding static campaign. No source changes or artificial timing gates
are introduced between the five cold runs.

A DP0-routed 400-token stream must have positive completion tokens below 400,
no finish reason or DONE marker, and a live client immediately before the
owned DP3 process group is killed. The pre-kill chunk and timestamp are saved.
DP3 is an EP participant even though the request is routed to DP0.

The kill/recovery/verification subprocess has a total 180-second timeout, with
a five-second termination grace. Outer cleanup owns the server groups and stream
client. Pass gates include incident/admission handling, scale_down([3]) accepted
and completed topology, three surviving schedulers, rejected DP3 routing, and
HTTP 200 plus registered known-output oracle checks on each of DP0, DP1 and DP2.
Startup is outside the fault-stage deadline. There is no injected dummy repair.

Artifacts are saved separately under
`work/ft-nohca-static-debug/artifacts/inflight-effective-rN/`. Each contains raw
rank logs, request/response and stream evidence, provenance, assertions and
owned process/port cleanup checks. The local aggregate evidence is
`work/ft-nohca-static-debug/inflight-evidence-summary.json`.

Shared GPU occupancy changed during this campaign. After round 2, GPU1 had an
existing non-task process PID 289928 using 45578 MiB, leaving 52257 MiB available.
After round 3, GPUs2/3 each had 51673 MiB available. All selected GPUs still met
the greater-than-30-GiB rule; exact existing PID/memory snapshots are retained in
the resource/provenance artifacts. No existing external process was controlled.
Thus the code/configuration is fixed, but external GPU load was not constant.

## Results

| Cold run | Tokens observed immediately before kill (limit 400) | Fault stage seconds | Result |
| --- | ---: | ---: | --- |
| inflight-effective-r1 | 92 | 69 | PASS |
| inflight-effective-r2 | 91 | 69 | PASS |
| inflight-effective-r3 | 93 | 79 | PASS |
| inflight-effective-r4 | 93 | 70 | PASS |
| inflight-effective-r5 | 92 | 70 | PASS |

Each run passed all 56 assertions. All pre-kill snapshots had
`finish_reason=null` and no DONE marker. On each survivor, logs show exactly one
scale_down command receipt with `paused=True`; the common MLP sequence was 3948,
3852, 4079, 3667 and 4110 respectively. Every run completed the three routed
post-shrink HTTP 200 and known-output oracle checks. Every owned cleanup/resource
check passed; the final resource snapshot had no other compute workload on the
selected GPUs.

Observed failures for this five-run natural inflight campaign: **0/5**. These
passes do not prove the earlier intermittent mixed-exit failure is fixed, and
do not include the earlier artificially gated inflight experiments or rejoin.
