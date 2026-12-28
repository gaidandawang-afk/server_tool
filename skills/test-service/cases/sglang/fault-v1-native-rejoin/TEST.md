# native-rejoin

Source branches: `codex/ft-40078-v1-review` and FT v1 branches with the same API.
Run once per cold start on one no-HCA H20 host using DeepSeek-V2-Lite-Chat BF16, mooncake EP and Mooncake PG. Use a dedicated network namespace, static routing, decode graphs, overlap enabled and at least 12 profile ports.

FT disabled. Three logical nodes, one GPU each. Lose node 1, drive native EPLB and recover the node. Verify actual reply counts 3/2/3 and surviving routes without imposing FT abort semantics.

Wait for each phase before issuing the next command. A recovery requires its own ID, no outstanding state or error and the expected engine set. Check every live route with a three-token greedy completion [25, 185, 185] and finite logprob deltas at most 0.05 against the baseline before replacement. Post-rejoin checks cover availability and routing only. Preserve launch PIDs, server logs, status history, per-request responses, control replies and assertions.jsonl. Fail on timeout, missed assertions or remaining owned processes.
