# FT key regression after PR #33728 — 2026-10-15

All three requested functional scenarios passed: kill/pause/scale-down, native rejoin, and decode CUDA Graph rejoin. Five independent cold runs passed **302/302 assertions**, with ordinary rejoin passing all three required cold repetitions. No failures or reruns occurred.

Formal source: `fault-tolerance` at `dbc93a96e53af7a5a28d93dafbbfe25c6b0b4ea2`. GPU source: `codex/debug/ft-pr40078-key-20261015` at `0dbfee3b96e2f0fff1f662467a69bd43b9e6242e`. The GPU branch adds only the previously authorized Mooncake replacement-buffer deferred-connection fix. The formal branch was not edited or pushed.

The formal source contains upstream commit `87ed1b9526` ([PR #33728](https://github.com/sgl-project/sglang/pull/33728)), including physical-rank to DP-replica health aggregation. The older separate aggregation patch was not reapplied. Mooncake connect_on_init=False remains a GPU-only source fix; these results do not validate the unpatched formal tree in isolation.

## Configuration

- Four H20 GPUs: 4,5,6,7; ports 6270–6279. New task/source/artifact roots preserve all previous evidence.
- Qwen3-30B-A3B-FP8; TP=DP=EP=4; rejoin uses NNODES=4 with one GPU per logical node.
- r128, memory fraction 0.55, static dispatch, deterministic inference, random seed 468112651, overlap disabled.
- Mixed NVLink/TCP; sglang-kernel 0.4.9 with fp8_scaled_mm; Mooncake 0.3.12.post1 / d727290c wheel. Actual versions and import paths are recorded for every run.
- Graph case uses full decode graphs, prefill graphs disabled, capture batch sizes 1,2,4,8.
- FT control timeout 120s, observation 180s; native recovery 150s/180s; outer run 1200s.

These are the existing four-GPU FT regression contracts. They do not exercise PR #33728’s multi-rank attention-replica scale-up topology or an eight-GPU scale-up campaign.

## Results

| Scenario | Run | Assertions |
| --- | --- | ---: |
| `fault-kill-pause-scale-down` | `scale-down-r1` | 35/35 |
| `fault-kill-pause-scale-down-then-rejoin` | `rejoin-r1` | 63/63 |
| `fault-kill-pause-scale-down-then-rejoin-cudagraph` | `graph-rejoin-r1` | 78/78 |
| `fault-kill-pause-scale-down-then-rejoin` | `rejoin-r2` | 63/63 |
| `fault-kill-pause-scale-down-then-rejoin` | `rejoin-r3` | 63/63 |

Scale-down proved survivor self-pause, incident HTTP 503, matched-request-ID completion, forced EPLB, dead-DP route closure and registered survivor outputs.

Every ordinary rejoin run proved whole-node process-group loss, completed scale-down, correct degraded service, replacement isolation before native recovery, survivor native recovery, automatic four-healthy routing restoration, and registered DP3/DP0 outputs.

Graph rejoin additionally proved replacement capture before recovery driving, one startup capture per survivor and one replacement capture, recovered graph replay and clean node logs without illegal-address or fallback-dispatch errors.

## Evidence and final state

All task-local evidence is under `work/ft-pr40078-key-20261015/`: `manifest.json`, `commands.json`, `preflight.json`, per-run preflights/runner logs, `verified-summary.json`, `final-resource-check.json`, and `artifacts/<run>/`. The local flat profile is `ft-pr40078-key-20261015.local.env` in that directory.

Each artifact contains invocation with source commit and input SHA-256 hashes, source/container/dependency provenance, requests/responses, status snapshots, node/server logs, owned PGIDs, structured assertions, result and lifecycle control files. All inputs came from the committed server_tool contracts; no pass criteria or registered token oracle was changed.

Final checks: every run succeeded, the remote source is clean at the expected GPU commit, no task-owned runner or service process remains, selected ports are bindable, and each selected GPU is back to 14 MiB used / 97857 MiB free. Local formal and GPU source worktrees remain clean. Task directories, branches and artifacts were retained. No community push was performed.
