# EPLB omission and static/dynamic shrink comparison

## Conclusion

With `--enable-eplb --elastic-ep-backend mooncake`, omitting
`--eplb-algorithm` resolves `auto` to `elasticity_aware`. The omitted and
explicit runs produced identical outputs and returned logprobs.
Switching dispatch from static to dynamic also produced identical measured
outputs before/after shrink and against the static run. No numerical
difference was observed in this bounded workload; this is not a general
accuracy claim for NPU, concurrency, long sequences, or other kernels.

## Provenance and workload

- Source: `codex/debug/ft-dispatch-ab`, unchanged `codex/dev/ft-nohca`
  commit `c376a181992426f915a2a08bfc7509e458df5119`.
- Test: `dispatch-scale-ab`, runner commit `4ca045a` (initial case `0e60fae`).
- Profile: local `profiles/ft-dispatch-ab.local.env`.
- Qwen3-30B-A3B-FP8, H20 GPUs 1/2/3/6, TP=DP=EP=4, redundant experts 128,
  deterministic inference, seed 468112651, overlap/graphs off, DeepGEMM,
  Triton attention, Mooncake NVLink payload/TCP control, no HCA.
- Kernel 0.4.6.post1; Mooncake 0.3.12.post1. Full paths/hashes and GPU
  preflight records are preserved in each run's provenance.
- Three prompts: integer counting, 17*23 explanation, sky-color explanation.
  Each produces 16 greedy tokens with ignore_eos, token logprobs and top-5.
- Sequential requests to DP0/2/3, two repetitions per prompt/rank,
  before and after shrink: 36 requests per successful run, 108 total.
- Kill only the task-owned DP1 scheduler, wait for survivors to pause,
  apply scale_down([1]), require health and three scheduler processes plus
  forced EPLB, then collect post-shrink responses.

Command template:

```powershell
python skills/test-service/scripts/run-case.py --profile profiles/ft-dispatch-ab.local.env --case sglang/dispatch-scale-ab --name explicit-static-r2 --timeout 1800 --allow-busy-gpus
```

## Results

| Run | EPLB flag | Dispatch | Gates | Shrink before/after token equality |
| --- | --- | --- | --- | --- |
| explicit-static-r2 | elasticity_aware | static | 22/22 | 18/18 |
| omit-static-r1 | omitted | static | 22/22 | 18/18 |
| explicit-dynamic-r1 | elasticity_aware | dynamic | 22/22 | 18/18 |

Each run's before-repeat and after-repeat comparisons match 9/9 each.
Omitted vs explicit matches 36/36; dynamic vs static matches 36/36.
Maximum returned selected-token logprob absolute difference is 0 in all
comparisons. Dynamic vs static top-5 token/logprob records also match in
all 36 requests (576 generated steps). This does not compare raw logits.

The initial `explicit-static-r1` successfully collected 18 pre-shrink requests
but attempted scale-down while all ranks were healthy. The FT API rejected it
with `scale_down_requires_unresolved_expected_dp_fault`. This was a test
precondition error, corrected by using the existing fault/pause/shrink flow;
it is not evidence against either dispatch algorithm. Its artifacts remain.

All four runs assert owned-process cleanup and source cleanliness. The three
successful runs exit 0. No product-source modification or foreign-process
cleanup was performed.

## Evidence and interpretation

Local: `work/ft-dispatch-ab/artifacts/<run>/output/`.
Remote: `/data2/iws/tasks/ft-dispatch-ab/runs/<run>/output/`.
Files include `resolved-dispatch.json`, all 36 request/response JSON records,
FT status/control JSON, `assertions.jsonl`, server log, and provenance.
Local aggregate: `work/ft-dispatch-ab/comparison.json`; reproduction helper:
`work/ft-dispatch-ab/compare.py`.

`parallel_hook.handle_elastic_ep` resolves auto EPLB to elasticity_aware.
`expert_location_dispatch._topk_ids_logical_to_physical_dynamic` chooses among
physical replicas of the same logical expert; under Mooncake it uses random
replica selection. That changes placement choice, not logical expert identity.
The run's server arguments prove dynamic was selected; no per-dispatch routing
trace was collected. Tests measure returned-output consistency, not benchmark
accuracy or a proof of equivalence for every possible input. They do not
attribute behavior to FT via a native no-FT control.
