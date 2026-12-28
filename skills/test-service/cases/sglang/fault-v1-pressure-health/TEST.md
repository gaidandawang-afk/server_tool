# pressure-health

Source branches: `codex/ft-40078-v1-review` and FT v1 branches with the same API.
Run once per cold start on one no-HCA H20 host using DeepSeek-V2-Lite-Chat BF16, mooncake EP and Mooncake PG. Use a dedicated network namespace, static routing, decode graphs, overlap enabled and at least 12 profile ports.

Use two GPUs. Send 10 round-robin requests/s plus 10 /health_generate probes/s. Measure HTTP header send times for each workload. Allow one extra 100 ms period of scheduling jitter and 1% average rate deviation. Kill DP1 with 40 streaming requests in decode and drive scale_down while requests continue. Use 8 and 1024 tokens and 65 and 85 second read timeouts for short requests and streams respectively. Check DP0 stream aborts, DP1 stream timeouts, post-recovery traffic and requests.jsonl. Classify initial send failures by the DPC rejection message. Report missing occurrences as uncovered. Short timeouts without a server acknowledgement have unknown placement.

Wait for each phase before issuing the next command. A recovery requires its own ID, no outstanding state or error and the expected engine set. Check every live route with a three-token greedy completion [25, 185, 185] and finite logprob deltas at most 0.05 against the baseline before replacement. Post-rejoin checks cover availability and routing only. Preserve launch PIDs, server logs, status history, per-request responses, control replies and assertions.jsonl. Fail on timeout, missed assertions or remaining owned processes.
