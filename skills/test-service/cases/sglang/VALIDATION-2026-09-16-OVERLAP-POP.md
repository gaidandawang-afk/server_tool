# Real overlap dequeue-order comparison

## Conclusion

The tested scenario does **not** demonstrate that pop-after-success is necessary
for FT cleanup. Pop-before-processing and pop-after-success both abort and release
the live request exactly once, with identical final KV accounting. No request
owning KV was exclusive to the result queue in the observed snapshots.

This is bounded evidence, not a proof of global redundancy or a recommendation
to remove the guard. It does not validate all exception locations, chunked
prefill, beam/speculative decoding, disaggregation or asynchronous KV offload.

## Source and environment

- Current baseline: `codex/dev/ft-nohca`,
  `c376a181992426f915a2a08bfc7509e458df5119`.
- Diagnostic branch: `codex/debug/ft-overlap-pop-proof`,
  `4592e906e20d56844ed76d99e9e2aad0409193ce`.
- Committed case: `sglang/fault-overlap-pop-proof`, server_tool `7a9f2c7`.
- Historical motivating commit: `54ee9906ea773dbe15188deac58b09f8af414bb1`,
  `fix(ft): discard the full overlap fault window`. This experiment restores
  only the old dequeue ordering on the current baseline; it does not revert the
  entire historical patch or run its historical parent tree.
- TP=DP=EP=4, overlap enabled, FT continue, local_ctrl enabled, Qwen3-30B-A3B-FP8,
  max running requests 8 globally (observed DP1 batch size up to 2), KV capacity
  4096 per scheduler, CUDA graphs disabled, static expert dispatch, seed468112651.
- GPU5 preflight initially failed the >30GiB rule; no service was launched.
  User explicitly authorized GPUs1,2,3,6. Fresh available memory was
  70710/70710/70710/97853 MiB. Existing foreign processes were preserved.

## Real request flow and injection

Both cold runs use the same committed source and case. Environment
`SGLANG_TEST_OVERLAP_POP=old|new` selects the two dequeue orders; all FT cleanup
logic is identical. No scheduler batch, request list or chunked reference is
artificially cleared. Real forward results populate the overlap queue.

Eight concurrent DP1 HTTP requests use output lengths 1,2,4,8,16,32,48,64.
Every response must be HTTP200, produce the requested token count and finish
without abort. Actual batches contain up to two requests; these observations
include filtering of completed requests while stale result snapshots remain.

After those responses, request R=`probe-fault` asks for 64 tokens. At a decode
result with four previously committed output tokens, a host exception is
injected inside `Scheduler.process_batch_result`, after load publication and
before the decode result processor. The diagnostic first synchronizes launched
GPU work to make the cleanup accounting audit safe. It does not change request
membership; this is an injected host failure, not a native device-failure test.

## Results

| Evidence | Old: pop before processing | New: pop after success |
|---|---:|---:|
| Run | pop-proof-r1-old | pop-proof-r1-new |
| UTC interval | 10:17:10–10:19:24 | 10:20:32–10:22:26 |
| Assertions | 16/16 | 16/16 |
| Result-processing snapshots | 119 | 121 |
| Queue-exclusive request observations | 5 | 8 |
| Queue-exclusive observations still owning KV | 0 | 0 |
| R HTTP abort | 503 | 503 |
| R termination notification count | 1 | 1 |
| R release count | 1 | 1 |
| R holds KV after cleanup | false | false |
| R request row after cleanup | None | None |

At injection R is unfinished, has four output tokens and holds 15 allocated KV
slots in both runs. Different scheduling order gives row1/forward119 in old,
row2/forward121 in new; the relevant request/KV state is otherwise matched.

| R reachable at exception | Old | New |
|---|---|---|
| cur_batch_for_debug | yes | yes |
| last_batch | yes | yes |
| running_batch | yes | yes |
| chunked_req | no | no |
| result_queue | yes: next result snapshot | yes: current and next snapshots |

Therefore even the old queue still contains a later snapshot of R, in addition
to the three other scheduler references. The deduplication by request ID ensures
one notification and one release. All queue-exclusive observations from warm
traffic were finished requests with holds_kv=false, allocated=0 and row=None;
they do not demonstrate an orphaned KV owner.

Pool accounting is identical in both runs:

- Before discard: free=4017, evictable=64, protected=10, free request rows=1.
- After discard: free=4022, evictable=74, protected=0, free request rows=2.
- Five exclusive KV slots were reclaimed (including the uncommitted overlap
  tail); ten shared prefix slots became evictable. 4022+74=4096 total capacity.
- Free-page and free-row lists contain no duplicates; no pending free group.
- The production cleanup reports success. Owned process cleanup and source
  cleanliness checks pass for both runs.

## Interpretation of code paths

`ScheduleBatch.copy` preserves a separate request-list snapshot. Scheduling can
filter the mutable last/running batches. In the ordinary paths reviewed here,
decode retraction releases the request's memory before filtering its entry,
and completed-request processing releases KV before a later scheduling pass
filters the finished request. A list-membership difference alone is therefore
insufficient evidence of a leak. This is consistent with the observed snapshots;
it is not an exhaustive proof covering advanced execution modes.

The historical empty-batch test establishes queue retention on an exception,
but not a unique still-live KV owner. The current live-GPU comparison adds real
references, notification and allocator evidence, and still finds no necessity
witness for the changed dequeue order in this scenario.

## Commands and evidence

```powershell
python tools/server_tool.py --profile profiles/ft-overlap-pop-proof.local.env check
python skills/test-service/scripts/run-case.py --profile profiles/ft-overlap-pop-proof.local.env --case sglang/fault-overlap-pop-proof --name pop-proof-r1-old --timeout 900 --allow-busy-gpus
python tools/server_tool.py --profile profiles/ft-overlap-pop-proof.local.env check
python skills/test-service/scripts/run-case.py --profile profiles/ft-overlap-pop-proof.local.env --case sglang/fault-overlap-pop-proof --name pop-proof-r1-new --timeout 900 --allow-busy-gpus
```

- Local: `work/ft-overlap-pop-proof/artifacts/pop-proof-r1-{old,new}/`.
- Remote: `/data2/iws/tasks/ft-overlap-pop-proof/runs/pop-proof-r1-{old,new}/`.
- Outputs include server.log, probe-events.json, probe-summary.json, all nine
  HTTP request/response files, assertions.jsonl, package identities and initial
  status; runner artifacts retain provenance, script hashes and result status.
- Resource records: `work/ft-overlap-pop-proof/gpu-blocked.txt`,
  `preflight-old-authorized.json`, `preflight-old.txt`, `preflight-new.json`,
  `preflight-new.txt`, `final-resources.json`.

No production fix or debug experience pool update was made. Both diagnostic
worktree and remote evidence are retained.
