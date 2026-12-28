# Kill one scheduler and continue serving

Apply to SGLang branch `codex/dev/ft-nohca`; revalidate its exact selected HEAD. Run two bounded cold repetitions for
stability campaigns; one cold run is sufficient for a branch-usability validation round.

Also apply unchanged gates to `codex/debug/ft-local-ctrl-off`, derived from
`codex/dev/ft-nohca`, for the local-control ablation. Confirm the service log
reports `FT control ablation: local_ctrl=False step=4` before interpreting
the result; compare with the base branch using the same dependencies and model.

```powershell
python skills\test-service\scripts\run-case.py `
  --profile profiles\<profile>.local.env `
  --case sglang/fault-kill-continue-status-only `
  --name fault-kill-continue-status-only `
  --repeat 2 `
  --timeout 420
```

## Topology

- Model: compatible profile-selected MoE model
- TP=4, DP=4, EP=4 on the four profile-selected GPUs
- Mooncake TCP host transport with intra-node NVLink for GPU payloads
- Deterministic inference; overlap and CUDA graph disabled
- FT strategy: `continue`

## Ordered gates

1. Import the profile-selected kernel and Mooncake versions from their explicit roots.
2. Reach `0=healthy,1=healthy,2=healthy,3=healthy` with four schedulers.
3. Complete one ten-token baseline generation on each DP before fault injection, and require
   all four baselines to match.
4. Kill global scheduler rank 1.
5. Reach `0=healthy,1=dead,2=healthy,3=healthy` with exactly three schedulers.
6. Check DP0 routing and confirm that no recovery ID was issued.
7. Converge to HTTP 503 with an inactive-rank error for explicit routing to dead DP1 within
   180 seconds.
8. Return HTTP 200 on DP0, DP2 and DP3, with each survivor output belonging to the
   registered known-sequence set for the selected model and topology.
9. Stop the owned service process group and leave the source checkout clean.

## Required artifacts

Keep container and source provenance, imported package records, requests and responses, FT
status JSON, server log, owned PGID, four baseline responses and precision JSON files, three
post-fault known-sequence JSON files, assertions and result JSON.
