# FT with local control broadcast disabled

## Conclusion

On the tested Qwen configuration, disabling local control broadcast did not break
single-DP continue, pause/scale-down, or in-flight node loss followed by native
rejoin. All three existing contracts passed without relaxing their assertions.
These results do not support claiming that these FT paths require local control.
They do not establish equivalence for every topology, API, or performance workload.

## Source and configuration

- Base: `codex/dev/ft-nohca`, `c376a18199`.
- Experiment: `codex/debug/ft-local-ctrl-off`,
  `d2413daa21c997d5934f826cf42d2cf42469ec2a`.
- Local worktree: `work/ft-local-ctrl-off/source`.
- The experimental FT argument resolver forces
  `enable_dp_attention_local_control_broadcast=False`, overriding the existing
  launcher flag. A DPC log records the effective value and message step.
  No recovery implementation was changed.
- Profile: ignored `profiles/ft-local-ctrl-off.local.env`.
- Qwen3-30B-A3B-FP8, TP=DP=EP=4, 128 redundant experts, static placement,
  deterministic inference, overlap and CUDA Graph disabled.
- Authorized GPUs: 1,2,3,5. Ports: 6270-6279.
- Mooncake: `d727290c86e4c821a6fc4c22848ae5c0f269f4f5`, wheel SHA-256
  `2bba26627ee25372d07d6f15bd0f2407df0a6c447ad55bfbb55a828dbf9ac21e`.
- Kernel: `0.4.6.post1`, explicit cu130/cp312/torch2.13.0 dependency root.
- Container: `sglang-ssh-nightly-cu13-20260907`; full identity, dependency
  import paths, commands, input hashes and GPU PID snapshots are in artifacts.

## Results

One independent cold run per contract, on 2026-09-16:

| Run | Contract | Assertions | Result |
| --- | --- | --- | --- |
| `continue-off-r1` | `fault-kill-continue-status-only` | 32/32 | PASS |
| `pause-off-r1` | `fault-kill-pause-scale-down` | 35/35 | PASS |
| `rejoin-off-r1` | `fault-kill-pause-scale-down-then-rejoin` | 63/63 | PASS |

The first two cases killed DP1. Baseline inference, fault status, inactive routing,
survivor generation and registered precision oracles passed. The pause case also
passed self-pause, admission closure, accepted/completed scale-down and forced EPLB.

The third case used four independent logical node process groups, killed node 3
during decode, completed scale-down and survivor inference, then started a native
replacement. Admission remained closed for that node until recovery; native
recovery, automatic route reopening and replacement/survivor precision passed.
All four original node logs and the replacement log record effective local control
as false. Every case completed with exit zero and passed owned-process cleanup
and source-cleanliness assertions.

The post-fault wait in the continue case included native fault convergence and
weight reload; the request eventually completed within the unchanged deadline.
It was not a reproduced hang.

## Reproduction and evidence

For each table row, substitute its run and contract names:

```powershell
python tools/server_tool.py --profile profiles/ft-local-ctrl-off.local.env run --name <run> --script skills/test-service/cases/sglang/<contract>/run.sh --attach skills/test-service/scripts:units --attach skills/test-service/assets/sglang:assets --timeout <seconds> --allow-busy-gpus
python tools/server_tool.py --profile profiles/ft-local-ctrl-off.local.env status --name <run>
python tools/server_tool.py --profile profiles/ft-local-ctrl-off.local.env fetch --name <run>
```

Timeouts were 600 seconds for continue and pause, 1000 for rejoin. New executions
must use new run names. Source commits are derived from the selected branch HEAD.

Local evidence: `work/ft-local-ctrl-off/artifacts/<run>/`, including
`output/result.json`, `output/assertions.jsonl`, service/node logs, responses and
control/provenance files. Remote evidence:
`/data2/iws/tasks/ft-local-ctrl-off/runs/<run>/`.

Final resource inspection is saved in `work/ft-local-ctrl-off/final-resources.json`:
no listeners on the task port range, no remaining SGLang processes in the task
container, and the same pre-existing GPU PIDs and memory use as before testing.
The source branch, worktree and remote artifacts were retained.

## Limits

No failing behavior was observed, so a fresh `local_ctrl=True` control run was not
needed to attribute a failure and was not executed. The three cold runs are
scenario coverage, not repeated stability measurements. Recoverable exception /
retry, multi-fault sequences, attention TP greater than one, CUDA Graph, overlap,
runtime EP expansion, other models and performance equivalence remain untested.
No experience-pool entries were added and no findings were published externally.
