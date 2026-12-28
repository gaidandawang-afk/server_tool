# moon-middle

Source branches: `codex/ft-40078-v1-review` and FT v1 branches with the same API.
Run once per cold start on one no-HCA H20 host using DeepSeek-V2-Lite-Chat BF16, mooncake EP and Mooncake PG. Use a dedicated network namespace, static routing, decode graphs, overlap enabled and at least 12 profile ports.

TP3/DP3. Verify healthy retry rejection, targeted pause and 503, then retry. Pause again, kill the owned DP1 scheduler, remove it and retry on the remaining two. Require two control replies, successful flush, graph replay and round robin on both survivors. The removed route must still return 503.

Wait for each phase before issuing the next command. A recovery requires its own ID, no outstanding state or error and the expected engine set. Check every live route with a three-token greedy completion [25, 185, 185] and finite logprob deltas at most 0.05 against the baseline before replacement. Post-rejoin checks cover availability and routing only. Preserve launch PIDs, server logs, status history, per-request responses, control replies and assertions.jsonl. Fail on timeout, missed assertions or remaining owned processes.
