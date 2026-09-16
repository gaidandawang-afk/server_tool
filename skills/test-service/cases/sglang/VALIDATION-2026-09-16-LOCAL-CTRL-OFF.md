# FT with local control broadcast disabled

## Conclusion

On the tested Qwen configuration, disabling local control broadcast did not break
single-DP continue, pause/scale-down, or in-flight node loss followed by native
rejoin. All three existing contracts passed without relaxing their assertions.
These results do not support claiming that these FT paths require local control.
They do not establish equivalence for every topology, API, or performance workload.

The follow-up below adds two passing exception cases and one failing attention-TP=2
case. The latter also fails with local control enabled at the same completion
barrier, so it does not isolate a local-control-off regression.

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

## Initial-round limits

No failing behavior was observed, so a fresh `local_ctrl=True` control run was not
needed to attribute a failure and was not executed. The three cold runs are
scenario coverage, not repeated stability measurements. Recoverable exception /
retry, multi-fault sequences, attention TP greater than one, CUDA Graph, overlap,
runtime EP expansion, other models and performance equivalence remain untested.
No experience-pool entries were added and no findings were published externally.

## Follow-up: unchanged cases and an enabled-control comparison

The user chose to retain explicit source-level configuration override. A temporary
revert was itself reverted: experiment HEAD is now
`2e1e6ad9b91a0ed477879fa83430629236593eaa`. Its tree is identical to `d2413daa21`;
relative to baseline `c376a18199`, the only difference remains six lines forcing
the flag false and one DPC configuration log. No FT recovery code changed.

All provisional launcher/profile-plumbing and case edits were withdrawn before
these runs. Existing `run.sh`, `TEST.md`, launch arguments, timeouts and assertions
were used unchanged. Startup logs verify effective false on the experimental
runs and true on the baseline run.

| Run | Case | Effective local control | Assertions | Result |
| --- | --- | --- | --- | --- |
| `exception-retry-off-r1` | `fault-exception-pause-retry` | False | 34/34 | PASS |
| `exception-continue-off-r1` | `fault-exception-continue-discard-resume` | False | 25/25 | PASS |
| `tp2-whole-dp-off-r1` | `fault-tpgt1-whole-dp-shutdown` | False | 22/24 | FAIL |
| `tp2-whole-dp-on-r1` | same whole-DP case | True | 22/24 | FAIL |

Exception retry retained four schedulers, completed retry without EPLB, and passed
all four registered output checks. Exception continue discarded the affected
request, retained all schedulers, and passed subsequent generation and precision.

The whole-DP case uses TP=4, DP=2, attention TP=2. Both runs completed baseline
inference, killed global rank 2, confirmed rank 3 still alive before apply, rejected
generation, and accepted scale-down. Both then failed `status_scaled_down_complete`
with `pending_request_id=None;states=0=unhealthy,1=dead`; `case_result` is the other
failed assertion. Both logs enter EPLB on the two survivors, then end in the same
`_apply_scale_down` line 187 -> `_send_command_collect` line 416 `TimeoutError`,
before route publication. This establishes a shared observed failure, not an
identified root cause or proof that the two modes are equivalent.

The experiment uses `profiles/ft-local-ctrl-more-off.local.env`, GPUs 1,2,3,5,
ports 6270-6279 and the same model/dependencies as the first round. The enabled
control uses `profiles/ft-local-ctrl-on.local.env`, clean baseline `c376a18199`,
the same GPUs/model/dependencies and isolated ports 6280-6289. Commands:

```powershell
python skills/test-service/scripts/run-case.py --profile profiles/<profile>.local.env --case sglang/<case> --name <run> --timeout 600 --allow-busy-gpus
```

Each table row is one cold run. Artifacts including commands, hashes, responses,
stdout/stderr, service logs and result JSON are under
`work/ft-local-ctrl-more-off/artifacts/<run>/` for false and
`work/ft-local-ctrl-on/artifacts/tp2-whole-dp-on-r1/` for true; corresponding remote
roots are `/data2/iws/tasks/ft-local-ctrl-more-off/runs/` and
`/data2/iws/tasks/ft-local-ctrl-on/runs/`. New repetitions require new run names.

Final inspection in `work/ft-local-ctrl-more-off/final-resources.json` found no
SGLang processes or listeners on 6270-6289; the original GPU PIDs and memory use
were preserved. All four runs passed owned-process cleanup and source cleanliness.
The experience pool was read after the failure; no entries were added or voted on.
No repair or stable-repeat claim is made. Multi-fault sequences, CUDA Graph,
overlap, other models and performance remain outside this follow-up.
