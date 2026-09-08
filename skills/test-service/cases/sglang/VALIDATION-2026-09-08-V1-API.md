# Versioned FT API validation on the rebased nightly branch

## Result

2026-09-08: all 16 active contracts passed on the versioned FT API, across 19 cold runs
and 815/815 assertions. This includes both overlap modes, three independent continuous
scale-down runs, native rejoin and decode CUDA Graph rejoin. Other cases ran once;
this is a branch-usability round, not a repeated stability campaign for every case.

## Formal source changes

- SGLang branch `codex/ft-vllm-api-pr-ready`, commit
  `60a8a34d51a3b151fa2d52b0f4ade4ce14d41a62`:
  GET `/v1/fault_tolerance/status`, POST `/v1/fault_tolerance/apply`, and the accepted
  response's polling URL use the v1 prefix. Old unversioned URLs are removed.
- server_tool branch `codex/test/ft-pr-ready-nightly`, API migration `c901960`,
  current-contract index `986389a`, model-specific capacity correction `b6c66ab`.
- The original server_tool branch `codex/test/ft-vllm-api-refactor` remains at
  `c2bb0ac57f8122414f529f8ae0ac0fa107aafdc2`, preserving the old unversioned cases.
- The product patch was committed in an independent local worktree, then fast-forwarded
  onto the formal branch before remote execution. No tracked source was edited remotely.
- Local contract tests: 40/40. Changed shell syntax and `git diff --check` passed.

The rejection contract proves both old URLs return HTTP 404, the new status endpoint
returns HTTP 200, and the new apply endpoint retains HTTP 202 acceptance, the exact v1
poll URL, request-ID correlation, asynchronous rejection, and synchronous 400/409 errors.
The no-FT case verifies the new status URL still returns HTTP 503 when FT is disabled.

The continuous scale-down contract already required model-aware single-survivor capacity,
but its script hardcoded Qwen's 384 redundant experts. The script now reads the model's
logical expert count and requires three times that count for EP4; DeepSeek uses r192.
Three actual r192 runs passed without changing the precision oracle.

## Environment

- Base image: `lmsysorg/sglang:nightly-dev-cu13-20260907-30705c00`.
- Container: `sglang-ssh-nightly-cu13-20260907`, ID
  `0c9ee598961aaaf5e7b536a38e53c9a8c9de4720fd8df3267dbbb05d8924389d`.
- Derived image digest:
  `sha256:651781610bc684644cb9e7fb234f032b1a5ab934165182cb213525e193507ac6`.
- Python 3.12, Torch 2.13.0+cu130, kernel 0.4.6.post1.
- Mooncake source unchanged at `d727290c86e4c821a6fc4c22848ae5c0f269f4f5`,
  rebuilt as 0.3.12.post1 against the image's Torch 2.13. Each run verifies the package
  root, version and wheel SHA-256. Full environment build evidence remains in
  `VALIDATION-2026-09-08-NIGHTLY-PR-READY.md` and its linked artifacts.
- Model: `/data1/models/DeepSeek-V2-Lite-Chat`; GPU 1,2,3,5.
- Default: r64, static dispatch, deterministic inference, BF16 dispatch, mem fraction 0.7.
  Continuous scale-down: r192, mem fraction 0.45. CUDA Graph: decode-only.

## Runs

Profile abbreviations: `base` = `sglang-ft-nightly-cu13-v1`; `overlap`, `r192`, and
`cudagraph` append that suffix to the base name. All rows succeeded with zero failed assertions.

| Profile | Run name | Assertions |
| --- | --- | ---: |
| base | `v1-fault-exception-continue-discard-resume-r1` | 25/25 |
| base | `v1-fault-exception-pause-retry-r1` | 34/34 |
| base | `v1-fault-exception-pause-retry-timeout-r1` | 24/24 |
| base | `v1-fault-exception-pause-scale-down-r1` | 69/69 |
| base | `v1-fault-kill-continue-inflight-r1` | 22/22 |
| base | `v1-fault-kill-continue-status-only-r1` | 32/32 |
| base | `v1-fault-kill-continue-whole-node-rejoin-r1` | 51/51 |
| base | `v1-fault-kill-noft-native-inflight-r1` | 21/21 |
| base | `v1-fault-kill-pause-double-scale-down-r1` | 33/33 |
| base | `v1-fault-kill-pause-scale-down-r1` | 35/35 |
| base | `v1-fault-kill-pause-scale-down-then-rejoin-r1` | 63/63 |
| base | `v1-fault-kill-scale-down-exception-retry-r1` | 47/47 |
| base | `v1-fault-tpgt1-whole-dp-shutdown-r1` | 32/32 |
| base | `v1-rejection-r1` | 45/45 |
| overlap | `v1-fault-exception-pause-scale-down-r1` | 69/69 |
| r192 | `v1-fault-kill-pause-continuous-scale-down-r1-01` | 45/45 |
| r192 | `v1-fault-kill-pause-continuous-scale-down-r1-02` | 45/45 |
| r192 | `v1-fault-kill-pause-continuous-scale-down-r1-03` | 45/45 |
| cudagraph | `v1-fault-kill-pause-scale-down-then-rejoin-cudagraph-r1` | 78/78 |

## Reproduction and evidence

Run committed cases with the matching ignored local profile:

```powershell
python skills/test-service/scripts/run-case.py --profile profiles/<profile>.local.env --case sglang/<case> --name <new-unique-run> --timeout 900
```

Use `--repeat 3` for continuous scale-down. The local profiles specify the formal source
branch, explicit immutable dependency roots, GPU selection and exclusive paths/ports.
Base ports are 6240-6249; graph 6270-6279; r192 6280-6289; overlap 6290-6299.

Local evidence is under `D:/Codex/tools/server_tool/work/<profile>/artifacts/<run>/`.
Remote evidence remains at `/data2/iws/tasks/<profile>/runs/<run>/output/`.
Each output includes `result.json`, `assertions.jsonl`, source/container provenance,
input hashes, exact invocation, request/response evidence, server logs and cleanup assertions.
Remote source directories are `/data2/iws/projects/<profile>`.

The r192 and graph source directories were independently cloned, without hardlinks, from
the clean base task checkout already synchronized from the local formal commit. Their
HEAD and cleanliness were checked before the standard runner reused them. The preparation
script is `work/sglang-ft-nightly-cu13-v1/prepare-variant-sources.sh`, with retrieved evidence
in `work/nightly-cu13-20260907-bootstrap/artifacts/prepare-variant-sources.txt`.

Final checks: all four source directories clean at the expected commit; selected GPUs
have no compute processes. An initial port bind check returned EADDRINUSE shortly after
shutdown; the subsequent `/proc/net/tcp{,6}` inspection found no task sockets and all
four port ranges were bindable. Evidence is in bootstrap artifacts `v1-final-check.txt`
and `v1-final-socket-inspect.txt`. Existing unrelated processes were not controlled.
