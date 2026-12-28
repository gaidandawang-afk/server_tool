# node-loss

Source branches: `codex/ft-40078-v1-review` and FT v1 branches with the same API.
Run once per cold start on one no-HCA H20 host using DeepSeek-V2-Lite-Chat BF16, mooncake EP and Mooncake PG. Use a dedicated network namespace, static routing, decode graphs, overlap enabled and at least 12 profile ports.

Two logical nodes on two GPUs. Kill only the non-primary Scheduler. Verify dead independently of self-pause. Trigger forward and verify unhealthy on the survivor before removing DP1. Verify control replies and DP0 generation.

Wait for each phase before issuing the next command. A recovery requires its own ID, no outstanding state or error and the expected engine set. Check every live route with a three-token greedy completion [25, 185, 185] and finite logprob deltas at most 0.05 against the baseline before replacement. Post-rejoin checks cover availability and routing only. Preserve launch PIDs, server logs, status history, per-request responses, control replies and assertions.jsonl. Fail on timeout, missed assertions or remaining owned processes.
