# fault-tolerance regression: stopped at user request (2026-09-17)

Source: `fault-tolerance@beec9d856b9d8173856ef1bc59b6eb296e18488c`. Test harness: `88a3587` on `codex/debug/ft-nohca-scale-timeouts`.
GPU 4,5,6,7, serial cold runs. Original Mooncake `d727290c86e4c821a6fc4c22848ae5c0f269f4f5`; original wheel SHA256 `2bba26627ee25372d07d6f15bd0f2407df0a6c447ad55bfbb55a828dbf9ac21e`. Default 30-second coordinator window, no Qwen filter or diagnostic instrumentation. Kernel 0.4.7, Qwen3-30B-A3B-FP8.
Control/observation budgets in this continuation: 120/180 seconds. Earlier c01-c05 first-round passes used 60/90 seconds; retain this configuration distinction. c06 runs both overlap modes. c10 uses r384 and memory fraction 0.45; other ordinary runs use r128 and 0.55.

This continuation: **31/31 PASS**, **1337/1337 assertions**, zero failures. Combined with five prior first-round passes and three c09 idle-GPU passes: **39 completed successful executions**, **1605/1605 assertions**.
All sixteen cases have at least two passed cold rounds. c01-c04 and c09 have three. The user stopped the campaign during round three; c03 had finished and c04 had already started when the stop marker was installed, so c04 finished and the queue exited. No later case was launched.
The original target was 51 executions for 16 cases x 3 rounds plus the c06 overlap variants; **12 executions remain unrun**. Do not claim the three-round campaign is complete.

## Results by case

| Case | Contract | Round 1 | Round 2 | Round 3 |
| --- | --- | --- | --- | --- |
| c01 | fault-kill-noft-native-inflight | PASS 21/21 | PASS 21/21 | PASS 21/21 |
| c02 | fault-kill-continue-status-only | PASS 32/32 | PASS 32/32 | PASS 32/32 |
| c03 | fault-kill-pause-scale-down | PASS 35/35 | PASS 35/35 | PASS 35/35 |
| c04 | fault-exception-pause-retry | PASS 34/34 | PASS 34/34 | PASS 34/34 |
| c05 | fault-kill-scale-down-exception-retry | PASS 47/47 | PASS 47/47 | Not run |
| c06 | fault-exception-pause-scale-down | base PASS 69/69; overlap PASS 69/69 | base PASS 69/69; overlap PASS 69/69 | Not run |
| c07 | fault-tpgt1-whole-dp-shutdown | PASS 32/32 | PASS 32/32 | Not run |
| c08 | fault-kill-continue-inflight | PASS 22/22 | PASS 22/22 | Not run |
| c09 | fault-kill-pause-double-scale-down | PASS 33/33 | PASS 33/33 | PASS 33/33 |
| c10 | fault-kill-pause-continuous-scale-down | PASS 45/45 | PASS 45/45 | Not run |
| c11 | fault-rejection-contracts | PASS 45/45 | PASS 45/45 | Not run |
| c12 | fault-kill-continue-whole-node-rejoin | PASS 51/51 | PASS 51/51 | Not run |
| c13 | fault-kill-pause-scale-down-then-rejoin | PASS 63/63 | PASS 63/63 | Not run |
| c14 | fault-kill-pause-scale-down-then-rejoin-cudagraph | PASS 78/78 | PASS 78/78 | Not run |
| c15 | fault-exception-continue-discard-resume | PASS 25/25 | PASS 25/25 | Not run |
| c16 | fault-exception-pause-retry-timeout | PASS 24/24 | PASS 24/24 | Not run |

## Preserved failures and scope

Earlier c09 failures on GPU0-3 remain in `work/ft-formal-full-20260917-b`, `work/ft-formal-full-20260917-b-t120`, and `work/ft-formal-full-20260917`. They are not erased or relabeled by this continuation. Unchanged formal source had a 60-second timeout failure and two 120-second-budget failures; subsequent diagnostic runs also failed. The three idle-GPU successes are mitigation evidence, not a fix or a probability guarantee for the cross-round MLP/EPLB divergence.

## Evidence and cleanup

Local continuation manifests, exact commands, preflights, stop marker and cleanup audit: `work/ft-full-resume-20260917/`. Results: `results-all.json`, `prior-results.json`, `summary.json`, `cleanup.json`. Every completed result was reread and checked against the exact source commit, exit code and assertion records. All recorded service PGIDs are absent in the final remote process audit; GPU observations and unrelated compute processes are preserved in cleanup.json.
Remote task roots: `/data2/iws/tasks/ft-full-resume-20260917`, with `-overlap` and `-r384` variants. Their port bases are 6210, 6240, 6260 respectively. No code or test criteria were changed.

| Run | Artifact directory |
| --- | --- |
| c01-base-r1-a1 | `D:\Codex\tools\server_tool\work\ft-formal-full-20260917\artifacts\c01-base-r1-a1` |
| c02-base-r1-a1 | `D:\Codex\tools\server_tool\work\ft-formal-full-20260917\artifacts\c02-base-r1-a1` |
| c03-base-r1-a1 | `D:\Codex\tools\server_tool\work\ft-formal-full-20260917\artifacts\c03-base-r1-a1` |
| c04-base-r1-a1 | `D:\Codex\tools\server_tool\work\ft-formal-full-20260917\artifacts\c04-base-r1-a1` |
| c05-base-r1-a1 | `D:\Codex\tools\server_tool\work\ft-formal-full-20260917\artifacts\c05-base-r1-a1-final` |
| c09-idle-r1 | `D:\Codex\tools\server_tool\work\ft-c09-idle-20260917\artifacts\c09-idle-r1` |
| c09-idle-r2 | `D:\Codex\tools\server_tool\work\ft-c09-idle-20260917\artifacts\c09-idle-r2` |
| c09-idle-r3 | `D:\Codex\tools\server_tool\work\ft-c09-idle-20260917\artifacts\c09-idle-r3` |
| c06-base-r1-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c06-base-r1-resume1` |
| c06-overlap-r1-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917-overlap\artifacts\c06-overlap-r1-resume1` |
| c07-base-r1-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c07-base-r1-resume1` |
| c08-base-r1-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c08-base-r1-resume1` |
| c10-r384-r1-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917-r384\artifacts\c10-r384-r1-resume1` |
| c11-base-r1-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c11-base-r1-resume1` |
| c12-base-r1-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c12-base-r1-resume1` |
| c13-base-r1-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c13-base-r1-resume1` |
| c14-base-r1-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c14-base-r1-resume1` |
| c15-base-r1-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c15-base-r1-resume1` |
| c16-base-r1-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c16-base-r1-resume1` |
| c01-base-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c01-base-r2-resume1` |
| c02-base-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c02-base-r2-resume1` |
| c03-base-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c03-base-r2-resume1` |
| c04-base-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c04-base-r2-resume1` |
| c05-base-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c05-base-r2-resume1` |
| c06-base-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c06-base-r2-resume1` |
| c06-overlap-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917-overlap\artifacts\c06-overlap-r2-resume1` |
| c07-base-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c07-base-r2-resume1` |
| c08-base-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c08-base-r2-resume1` |
| c10-r384-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917-r384\artifacts\c10-r384-r2-resume1` |
| c11-base-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c11-base-r2-resume1` |
| c12-base-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c12-base-r2-resume1` |
| c13-base-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c13-base-r2-resume1` |
| c14-base-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c14-base-r2-resume1` |
| c15-base-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c15-base-r2-resume1` |
| c16-base-r2-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c16-base-r2-resume1` |
| c01-base-r3-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c01-base-r3-resume1` |
| c02-base-r3-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c02-base-r3-resume1` |
| c03-base-r3-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c03-base-r3-resume1` |
| c04-base-r3-resume1 | `D:\Codex\tools\server_tool\work\ft-full-resume-20260917\artifacts\c04-base-r3-resume1` |
