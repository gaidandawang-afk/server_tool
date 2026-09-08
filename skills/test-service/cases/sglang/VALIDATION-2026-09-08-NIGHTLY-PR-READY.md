# Nightly PR-ready core FT validation — 2026-09-08

Four core contracts passed one bounded cold run each, totaling **210/210 assertions**.
This is a branch-usability check, not the complete sixteen-case suite or a repeated
stability campaign. No SGLang/Mooncake source changes or precision-oracle changes were made.

## Source and environment

- server_tool adaptations live on `codex/test/ft-pr-ready-nightly`.
  The original `codex/test/ft-vllm-api-refactor` branch was restored to
  `c2bb0ac57f8122414f529f8ae0ac0fa107aafdc2`, preserving its two pre-existing local commits.
- SGLang: `codex/ft-vllm-api-pr-ready` at
  `ff3eb4e991e9c4b017175586b9d8e9a37f531196`.
- Mooncake: unchanged `d727290c86e4c821a6fc4c22848ae5c0f269f4f5`, rebuilt for Torch 2.13;
  wheel SHA256 `2bba26627ee25372d07d6f15bd0f2407df0a6c447ad55bfbb55a828dbf9ac21e`.
- Base image: `lmsysorg/sglang:nightly-dev-cu13-20260907-30705c00`.
- Container: `sglang-ssh-nightly-cu13-20260907`, SSH port 6203; derived image
  `server-tool/sglang-ssh:nightly-dev-cu13-20260907-30705c00-sshpath2`.
- Python 3.12, Torch `2.13.0+cu130`, kernel `0.4.6.post1`, FlashInfer `0.6.18`,
  DeepGEMM `0.1.7`, Transformers `5.12.1`.
- DeepSeek-V2-Lite-Chat, redundant experts 64, static EP placement, deterministic
  inference, seed 468112651, mixed intra-node NVLink/TCP; GPU 1,2,3,5.
- Precision family: `deepseek-v2-lite-chat-bf16-d4t4e4-count10-no-overlap`.
  Every checked ten-token response matched an already-registered sequence.

## Results

| Contract | Run | Assertions | Finished (CST) |
| --- | --- | ---: | --- |
| `fault-exception-pause-retry` | `core-exception-retry-r1` | 34/34 | 11:28:48 |
| `fault-kill-pause-scale-down` | `core-kill-scale-down-r1` | 35/35 | 11:31:11 |
| `fault-kill-pause-scale-down-then-rejoin` | `core-scale-down-rejoin-r2` | 63/63 | 11:37:58 |
| `fault-kill-pause-scale-down-then-rejoin-cudagraph` | `core-cudagraph-rejoin-r1` | 78/78 | 11:41:25 |

Retry retained all four schedulers and did not run EPLB. Scale-down correlated the accepted
request ID with completion, closed the removed route, and verified all survivor outputs.
Rejoin restored four healthy nodes through native recovery and automatic route reopening.
The graph case verified replacement local-fast-path preparation and decode capture before
native join, recovery on survivors, registered outputs, graph replay and clean graph logs.
All successful runs exited zero and passed owned-process cleanup and source-cleanliness gates.

## Test adaptation and retained failure

`core-scale-down-rejoin-r1` failed 2 of 28 assertions (the configuration gate and aggregate
case result) before fault injection, despite four healthy nodes. The old gate expected
`ep_dispatch_algorithm='static'`; new SGLang logs a dictionary containing
`'ep_dispatch_algorithm': 'static'`. Actual dispatch and deterministic settings were correct.

Commit `a6c4944` accepts the two observed serializations while still requiring the selected
values. Six offline checks covered the real failed log, legacy format, and wrong-value
rejection; both shell scripts passed syntax checks. The original non-graph contract then
passed as r2, and the graph contract independently passed the same dispatch gate.
The 40 local `test_sglang_cases.py` tests also passed. The failed run remains preserved;
it has not been relabeled or overwritten. No experience-pool entry was changed.

## Profiles and evidence

Ordinary profile: `profiles/sglang-ft-nightly-cu13-20260907.local.env`, ports 6240–6249.
Graph profile: `profiles/sglang-ft-nightly-cu13-cudagraph.local.env`, ports 6270–6279,
separate task/source/artifact roots and explicit decode-only graph configuration.

Local evidence is under `work/<profile>/artifacts/<run>/output/`: result, assertions,
source/container provenance, dependency/import records, requests/responses, precision reports,
initial/rejoin node logs and owned PGIDs. Remote evidence is retained under
`/data2/iws/tasks/<profile>/runs/<run>/output`.

Fresh resource probes were performed before the cases. Final probes found no SGLang
processes, no compute processes on GPUs 1,2,3,5, and no listeners on either port range.
One immediate post-run bind probe transiently reported EADDRINUSE; the subsequent explicit
`/proc/net/tcp{,6}` inspection found no entries in 6270–6279. The SSH container is retained.

Commands used `skills/test-service/scripts/run-case.py --profile <profile> --case
sglang/<contract> --name <run> --timeout <seconds>`. Outer bounds were 900 seconds for
retry/scale-down, 1500 for rejoin, and 1800 for graph rejoin; product/phase deadlines remained
those of the committed contracts. Each run used its own name and evidence directory.
