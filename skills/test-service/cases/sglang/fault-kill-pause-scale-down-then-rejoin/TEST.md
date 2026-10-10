# Whole-DP scale-down and complete node-group rejoin

The fault-injection stream requests 400 output tokens to keep decode active
through the kill gate; completion of this stream is not required.

Applicable source branches: SGLang `fault-tolerance-fix` and `codex/dev/ft-nohca` with
`--elastic-ep-join-mode recover`, at
clean local HEAD with the Mooncake branch and wheel selected by the profile.

Also applicable to SGLang `fault-tolerance`: use three independent cold runs
for the branch regression campaign, preserving every outcome and reporting
passed runs out of three. The ordered gates and precision criteria below are unchanged.

The same gates apply to its `codex/debug/ft-local-ctrl-off` ablation branch.
Verify `local_ctrl=False` in the effective startup configuration on all nodes,
including the replacement node; retain the base branch as the matched control.

Validate the Mooncake Elastic EP FT source branch, kernel and Mooncake roots selected by the
task profile. One bounded cold pass is sufficient for a branch-usability round; every new
source HEAD requires fresh validation.

```powershell
python skills\test-service\scripts\run-case.py `
  --profile profiles\<profile>.local.env `
  --case sglang/fault-kill-pause-scale-down-then-rejoin `
  --name fault-kill-pause-scale-down-then-rejoin
```

## Topology

- Four independent one-GPU SGLang node process groups, one DP block per node
- TP=4, DP=4, EP=4, NNODES=4 with API ports `PORT_BASE..PORT_BASE+3`
- Distributed initialization port `PORT_BASE+4`
- Mooncake transport selected by `SGLANG_FT_MOONCAKE_TRANSPORT_MODE`; the
  `tcp-fallback` mode must log TCP-only startup and no intra-node NVLink transport
- Pause strategy, static expert placement, deterministic inference
- Native `--elastic-ep-join-mode recover`; no DP-scoped respawn or joiner

The default uses the registered ten-token request. Diagnostic variants may select the
existing dispatch, deterministic, request-style, token-count, and random-seed profile inputs,
but each variant requires its own run name and artifact directory.

## Ordered phases and barriers

1. Verify provenance, start four healthy node process groups, and complete one baseline
   inference.
2. Start a DP0 streaming request and prove it entered decode, then kill and confirm exit of
   node 3's complete owned process group. Reach `3=dead`; survivors may remain `healthy` or
   report `unhealthy` depending on whether they observe the failed in-flight collective.
   Prove admission returns HTTP 503 before scale-down.
3. Submit `scale_down([3])`, require HTTP 202 with the matching request ID, poll until
   `0=healthy,1=healthy,2=healthy,3=dead`, and wait for DP3 routing to return HTTP 503 with
   an inactive-rank error. Keep exactly the three survivor groups and generate correctly on DP0.
4. Only after the loss is committed by scale-down, start a complete NNODES=4 node-3 rejoin
   process group. Require its Scheduler process to exist while DP3 remains `dead` and
   unroutable.
5. While DP3 is still `dead`, route serialized survivor forwards to DP0. After each request
   returns, check for rank-3 recovery; if it is not complete, wait 10 seconds before retrying
   within the bounded Elastic EP recovery timeout. Require recovery on every survivor, then
   execute one post-recovery forward.
6. After native join lets the replacement Scheduler become ready and the DPC reports
   ProcessUp, the existing FT observation chain must automatically restore the expected mask
   and route. Reach four `healthy` ranks without calling `/v1/fault_tolerance/apply`.
7. Generate on DP3 and DP0, validate registered output, stop all four owned process groups,
   and leave the source checkout clean.

Automatic route reopening is gated by both process readiness and native data-plane recovery.
The two signals may arrive in either order; until both have been observed, DP3 remains `dead`
and unroutable. There is no public `disabled` state and no explicit FT recover operation.

## Required artifacts

Keep source/container/GPU provenance, effective case inputs, four initial node logs with
mixed-transport assertions and the node-3 rejoin log, all owned PGIDs, process-group kill
evidence, every request/response/status JSON, every recovery-drive response, native recovery
log evidence, precision JSON, `assertions.jsonl`, and `result.json`.
